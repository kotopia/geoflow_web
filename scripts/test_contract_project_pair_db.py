"""Disposable PostgreSQL integration; fixed local test DB, no deployment settings."""
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from django.conf import settings
DB={'ENGINE':'django.db.backends.postgresql','NAME':'geoflow_policy_test','USER':'postgres',
    'PASSWORD':'postgres','HOST':'127.0.0.1','PORT':'5432','CONN_MAX_AGE':0}
settings.configure(SECRET_KEY='isolated-policy-test',INSTALLED_APPS=['django.contrib.auth','django.contrib.contenttypes','control','control.catalog','geoflow_ops'],DATABASES={'default':{'ENGINE':'django.db.backends.sqlite3','NAME':':memory:'},'tenant':DB},USE_TZ=True)
import django;django.setup()
from django.core.exceptions import ValidationError
from django.db import connections,transaction,DatabaseError
from geoflow_ops.models import Contract,Project
from geoflow_ops.services.contract_project_pair import create_project_for_new_contract,create_project,save_project,save_contract
from scripts.ops import activate_contract_project_policy as activation
from importlib import import_module
from types import SimpleNamespace
from django.core.exceptions import PermissionDenied
from django.http import QueryDict
from django.test import RequestFactory, override_settings
from control.middleware import _set_threadlocal
from geoflow_ops.models import Estimate, EstimateRevision, MyOrgUnit, Partner, ProcessEvent
from geoflow_ops.services import estimates
from geoflow_ops.views_estimates import workspace

DDL='''DROP SCHEMA IF EXISTS prj CASCADE; DROP SCHEMA IF EXISTS ctr CASCADE;
CREATE SCHEMA ctr; CREATE SCHEMA prj;
CREATE TABLE ctr.contracts(id uuid PRIMARY KEY,legacy_id bigint,code text UNIQUE,name text NOT NULL,
start_date date,end_date date,amount numeric(14,0),status text,kind text,division text,
client_id uuid,sub_client_id uuid,org_unit_id uuid,ext jsonb,created_at timestamptz,updated_at timestamptz,description text);
CREATE TABLE prj.projects(id uuid PRIMARY KEY,contract_id uuid REFERENCES ctr.contracts(id),code text UNIQUE,name text,
start_date date,end_date date,status text,description text,org_unit_id uuid,ext jsonb,created_at timestamptz,updated_at timestamptz);
'''

class PolicyTests(unittest.TestCase):
    def setUp(self):
        with connections['tenant'].cursor() as cur: cur.execute(DDL)
    def contract(self,mode='SINGLE',code='A-26'):
        return Contract.objects.using('tenant').create(code=code,name='Contract',amount=12345,ext={'project_mode':mode,'keep':'preserved'})
    def values(self,name='Project',status='active'):
        return dict(name=name,status=status,start_date=None,end_date=None,description='Note')
    def test_single_atomic_sync_and_authoritative_name(self):
        with transaction.atomic(using='tenant'):
            c=self.contract();p=create_project_for_new_contract('tenant',c)
        self.assertEqual((p.name,p.code),('Contract','A-26-001'))
        c.name='Changed';save_contract('tenant',c,'SINGLE')
        p.refresh_from_db(using='tenant');self.assertEqual(p.name,'Changed')
        saved=save_project('tenant',p.pk,self.values('Bad'))
        self.assertEqual(saved.name,'Changed')
        self.assertEqual(Contract.objects.using('tenant').get(pk=c.pk).amount,12345)
        self.assertFalse(hasattr(p,'amount'))
    def test_multiple_modes_independent_and_automatic_single_name(self):
        c=self.contract('MULTIPLE');self.assertIsNone(create_project_for_new_contract('tenant',c))
        a=create_project('tenant',c.pk,self.values('A','complete'))
        b=create_project('tenant',c.pk,self.values('B','pause'))
        c.name='Renamed';save_contract('tenant',c,'MULTIPLE')
        a.refresh_from_db(using='tenant');b.refresh_from_db(using='tenant')
        self.assertEqual((a.name,b.name,a.status,b.status),('A','B','complete','pause'))
        with self.assertRaises(ValidationError):save_contract('tenant',c,'SINGLE')
        Project.objects.using('tenant').filter(pk=b.pk).delete()
        save_contract('tenant',c,'SINGLE')
        a.refresh_from_db(using='tenant');self.assertEqual(a.name,'Renamed')
    def test_sequence_survives_deletion_and_mode_change(self):
        c=self.contract();a=create_project_for_new_contract('tenant',c)
        save_contract('tenant',c,'MULTIPLE')
        b=create_project('tenant',c.pk,self.values('B'))
        self.assertEqual(b.code,'A-26-002')
        Project.objects.using('tenant').filter(pk=b.pk).delete()
        self.assertEqual(create_project('tenant',c.pk,self.values('C')).code,'A-26-003')
        c.refresh_from_db(using='tenant');self.assertEqual(c.ext['keep'],'preserved')
    def test_duplicate_warning_and_tenant_contract_lookup(self):
        c=self.contract('MULTIPLE');create_project('tenant',c.pk,self.values(' A  B '))
        with self.assertRaises(ValidationError):create_project('tenant',c.pk,self.values('a b'))
        other=create_project('tenant',c.pk,self.values('Other'))
        with self.assertRaises(ValidationError):save_project('tenant',other.pk,self.values('Ａ B'))
        self.assertEqual(Project.objects.using('tenant').get(pk=other.pk).name,'Other')
        from uuid import uuid4
        with self.assertRaises(Contract.DoesNotExist):create_project('tenant',uuid4(),self.values())
        with self.assertRaises(ValueError):create_project('default',c.pk,self.values())
    def test_concurrent_single_and_multiple(self):
        for mode in ['SINGLE','MULTIPLE']:
            c=self.contract(mode,mode)
            barrier=threading.Barrier(2)
            def worker(i):
                try:
                    barrier.wait(timeout=10)
                    return create_project('tenant',c.pk,self.values(str(i))).code
                except ValidationError:return None
                finally:connections['tenant'].close()
            with ThreadPoolExecutor(max_workers=2) as pool:result=list(pool.map(worker,[1,2]))
            if mode=='SINGLE':self.assertEqual(sum(x is not None for x in result),1)
            else:self.assertEqual(set(result),{'MULTIPLE-001','MULTIPLE-002'})
    def test_insert_failure_rolls_back_contract_and_counter(self):
        with patch('geoflow_ops.services.contract_project_pair.Project.objects.using') as using:
            using.return_value.filter.return_value.exists.return_value=False
            using.return_value.filter.return_value.values_list.return_value=[]
            using.return_value.create.side_effect=DatabaseError('synthetic')
            with self.assertRaises(DatabaseError):
                with transaction.atomic(using='tenant'):
                    c=self.contract();create_project_for_new_contract('tenant',c)
        self.assertEqual(Contract.objects.using('tenant').count(),0)
    def test_policy_requires_explicit_mode(self):
        c=self.contract();c.ext={};c.save(using='tenant')
        with self.assertRaises(ValidationError):create_project('tenant',c.pk,self.values())
        with self.assertRaises(ValidationError):save_contract('tenant',c,'INVALID')
    def fixture(self):
        c=self.contract();c.ext={'keep':1};c.save(using='tenant')
        p=Project.objects.using('tenant').create(contract=c,name='Old',code='CA26',status='pause',ext={'gis':'untouched'})
        with connections['tenant'].cursor() as cur:
            rows=activation.read_rows(cur)
        after=[{**r,'project_name':r['contract_name'],'project_code':r['contract_code']+'-001'} for r in rows]
        target={'count':1,'before':activation.signature(rows),'after':activation.signature(after)}
        return c,p,rows,target
    def test_data_conversion_identity_ext_and_retry(self):
        c,p,rows,target=self.fixture()
        self.assertFalse(activation.validate(rows,target))
        with transaction.atomic(using='tenant'):
            activation.apply(connections['tenant'],rows,target)
        c.refresh_from_db(using='tenant');p.refresh_from_db(using='tenant')
        self.assertEqual((p.pk,p.contract_id,p.code,p.name,p.status,p.ext),(p.pk,c.pk,'A-26-001','Contract','pause',{'gis':'untouched'}))
        self.assertEqual(c.ext,{'keep':1,'project_mode':'SINGLE','project_sequence':1})
        with connections['tenant'].cursor() as cur:self.assertTrue(activation.validate(activation.read_rows(cur),target))
    def test_conversion_failure_rolls_back_both_tables(self):
        c,p,rows,target=self.fixture()
        with self.assertRaises(RuntimeError):
            with transaction.atomic(using='tenant'):
                activation.apply(connections['tenant'],rows,{**target,'after':'invalid'})
        c.refresh_from_db(using='tenant');p.refresh_from_db(using='tenant')
        self.assertEqual((c.ext,p.code,p.name),({'keep':1},'CA26','Old'))
    def test_prepare_checks_constraints_indexes_and_snapshot(self):
        c,p,rows,target=self.fixture()
        with transaction.atomic(using='tenant'):
            with connections['tenant'].cursor() as cur:
                cur.execute("""SELECT conrelid::regclass::text,conname,contype,pg_get_constraintdef(oid)
                    FROM pg_constraint WHERE conrelid IN ('ctr.contracts'::regclass,'prj.projects'::regclass)
                    OR confrelid IN ('ctr.contracts'::regclass,'prj.projects'::regclass)""")
                target['constraints']=activation.digest(sorted([list(r) for r in cur.fetchall()]))
                cur.execute("SELECT schemaname,tablename,indexname,indexdef FROM pg_indexes WHERE schemaname IN ('ctr','prj')")
                target['indexes']=activation.digest(sorted([list(r) for r in cur.fetchall()]))
            checked,done=activation.prepare(connections['tenant'],target)
            self.assertFalse(done);self.assertEqual(len(checked),1)
            with connections['tenant'].cursor() as cur:cur.execute('CREATE UNIQUE INDEX unexpected_code ON prj.projects(code,name)')
            with self.assertRaisesRegex(RuntimeError,'indexes_changed'):
                activation.prepare(connections['tenant'],target)

    def test_snapshot_and_relation_guard(self):
        c,p,rows,target=self.fixture()
        rows[0]['project_name']='concurrent edit'
        with self.assertRaises(RuntimeError):activation.validate(rows,target)
        with self.assertRaises(RuntimeError):activation.validate(rows*2,target)


class EstimateTests(unittest.TestCase):
    def setUp(self):
        context = override_settings(
            DATABASE_ROUTERS=["control.db_router.TenantRouter"], CENTRAL_DB_ALIAS="default"
        )
        context.enable()
        self.addCleanup(context.disable)
        _set_threadlocal("tenant", False)
        self.addCleanup(_set_threadlocal, None, True)
        db = connections["tenant"]
        with db.cursor() as cur:
            cur.execute(DDL)
            cur.execute("DROP SCHEMA IF EXISTS ops CASCADE; CREATE SCHEMA ops")
        with db.schema_editor() as editor:
            for model in (MyOrgUnit, Partner, ProcessEvent):
                editor.create_model(model)
        with db.cursor() as cur:
            cur.execute(import_module("geoflow_ops.migrations.0086_estimates").SQL)
        self.seed()

    def seed(self):
        company = MyOrgUnit.objects.using("tenant").create(name="Company")
        client = Partner.objects.using("tenant").create(name="Client")
        self.fields = dict(
            action="save",
            kind="design",
            name="Example",
            sector="public",
            org_unit=company.pk,
            client=client.pk,
            item="A",
            unit="m",
            qty="2.355",
            price="101",
            adjustment="0",
            vat="add",
        )
        self.transfer = dict(
            action="transfer", code="C1", day="2026-01-01", amount="250", project_mode="SINGLE"
        )

    def data(self, **kw):
        data = QueryDict(mutable=True)
        data.update({k: str(v) for k, v in kw.items()})
        return data

    def estimate(self, owner=None, **kw):
        return estimates.update_estimate(
            "tenant", owner.pk if owner else None, self.data(**kw), "tester"
        )

    def contract(self, owner, **kw):
        return estimates.update_contract("tenant", owner.pk, self.data(**kw), "tester")[1]

    def test_design_conversion_and_revision(self):
        e, d = self.estimate(**self.fields)
        self.assertEqual(d.total, 260)
        _, q = self.estimate(e, **dict(self.fields, kind="quote", source=d.pk, price="100"))
        self.estimate(e, action="issue", revision=q.pk)
        self.estimate(e, action="submit", revision=q.pk)
        self.estimate(e, action="state", status="won")
        with patch("geoflow_ops.forms.settings_options", return_value=[("main", "원도급")]):
            c, _ = self.estimate(e, **self.transfer, source=d.pk, award=q.pk, kind="main")
        self.assertEqual(c.kind, "main")
        self.assertEqual(Project.objects.using("tenant").get().contract_id, c.pk)
        base = estimates.latest(estimates.revisions("tenant", c))
        self.assertEqual(
            (base.source_id, base.snapshot["award_id"], base.snapshot["adjustment"]),
            (d.pk, str(q.pk), -10),
        )
        with self.assertRaises(ValidationError):
            self.estimate(e, **self.transfer, source=d.pk)
        changes = dict(
            self.fields, action="change", source=d.pk, previous=base.pk, note="reason", qty="3"
        )
        a = self.contract(c, **changes)
        b = self.contract(c, **changes)
        self.assertEqual(Contract.objects.using("tenant").get().amount, 250)
        self.contract(c, action="apply", previous=base.pk, revision=a.pk, day="2026-01-02")
        with self.assertRaises(ValidationError):
            self.contract(c, action="apply", previous=a.pk, revision=b.pk, day="2026-01-02")
        self.assertEqual(Contract.objects.using("tenant").get().amount, 333)
        self.assertEqual(ProcessEvent.objects.using("tenant").count(), 2)
        self.assertEqual(EstimateRevision.objects.using("tenant").get(pk=d.pk).total, 260)
        with self.assertRaises(ValidationError):
            save_contract("tenant", c, "SINGLE")
        bundle = self.contract(
            c, action="kickoff", previous=a.pk, docs="lead", lead="name", day="2026-01-02"
        )
        self.assertEqual(bundle.snapshot["docs"][0]["body"], "name")

    def test_gis_design_conversion_and_change_preserves_original(self):
        import json
        from geoflow_ops.test_design_estimates import sample
        raw = sample()
        payload = dict(self.fields, pricing="gis", design_data=json.dumps(raw))
        owner, source = self.estimate(**payload)
        self.assertEqual(source.total, 10000000)
        self.assertEqual(owner.name, "Sample GIS DB구축 용역")
        self.estimate(owner, action="state", status="won")
        with patch("geoflow_ops.forms.settings_options", return_value=[("main", "원도급")]):
            contract, _ = self.estimate(owner, **dict(self.transfer, amount="9000000", source=source.pk, kind="main"))
        current = estimates.latest(estimates.revisions("tenant", contract))
        self.assertEqual(current.total, 9000000)
        self.assertEqual(current.snapshot["design"]["total"], 10000000)
        raw["facilities"][0]["exposed"] = ".228"
        raw["point_length"] = raw["review_length"] = ".228"
        change = self.contract(contract, **dict(payload, action="change", previous=current.pk,
            source=source.pk, design_data=json.dumps(raw), note="quantity change"))
        self.assertNotEqual(change.total, source.total)
        self.assertEqual(Contract.objects.using("tenant").get(pk=contract.pk).amount, 9000000)
        self.contract(contract, action="apply", previous=current.pk, revision=change.pk, day="2026-01-02")
        self.assertEqual(Contract.objects.using("tenant").get(pk=contract.pk).amount, change.total)
        source.refresh_from_db(using="tenant")
        self.assertEqual(source.total, 10000000)

    def test_private_quote_scope_and_atomic_failure(self):
        e, q = self.estimate(**dict(self.fields, kind="quote", sector="private"))
        other, d = self.estimate(**self.fields)
        self.estimate(e, action="state", status="won")
        with self.assertRaises(ValidationError):
            self.estimate(e, **self.transfer, source=d.pk, award=q.pk)
        with patch.object(estimates, "event", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.estimate(e, **self.transfer, source=q.pk, award=q.pk)
        self.assertFalse(Contract.objects.using("tenant").exists())
        self.assertFalse(Project.objects.using("tenant").exists())
        c, _ = self.estimate(e, **self.transfer, source=q.pk, award=q.pk)
        self.assertEqual(c.amount, 250)
        self.estimate(other, action="state", status="won")
        self.estimate(other, **dict(self.transfer, code="C2"), source=d.pk)

    def test_concurrent_conversion_creates_one_contract(self):
        e, d = self.estimate(**self.fields)
        self.estimate(e, action="state", status="won")
        barrier = threading.Barrier(2)

        def convert(i):
            _set_threadlocal("tenant", False)
            try:
                barrier.wait(timeout=10)
                self.estimate(e, **dict(self.transfer, code=f"C{i}"), source=d.pk)
                return True
            except ValidationError:
                return False
            finally:
                connections["tenant"].close()
                _set_threadlocal(None, True)

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(convert, range(2))), 1)
        self.assertEqual(Contract.objects.using("tenant").count(), 1)
        self.assertEqual(Project.objects.using("tenant").count(), 1)

    def test_malformed_and_unauthorized(self):
        for qty in ("NaN", "-3", "1e100", "1.0001"):
            with self.assertRaises(ValidationError):
                self.estimate(**dict(self.fields, qty=qty))
        self.assertFalse(Estimate.objects.using("tenant").exists())
        req = RequestFactory().post("/", self.transfer)
        req.user = SimpleNamespace(is_authenticated=True, username="tester")
        req.session = {"tenant_db_alias": "tenant", "gf_perms": ["contracts.view"]}
        with self.assertRaises(PermissionDenied):
            workspace(req)
        req.session["gf_perms"].append("contracts.edit")
        with self.assertRaises(PermissionDenied):
            workspace(req)
        req.session["tenant_db_alias"] = "default"
        with self.assertRaises(PermissionDenied):
            workspace(req)


if __name__ == "__main__":
    unittest.main(verbosity=2)
