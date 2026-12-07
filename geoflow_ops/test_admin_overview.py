from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4
from django.core.exceptions import PermissionDenied
from django.template import Context, Engine
from types import SimpleNamespace as Row
from unittest.mock import Mock, patch
from django.test import SimpleTestCase, RequestFactory
from geoflow_ops.services.dashboard import can_view_ending_contracts, filter_records, summary_card, visible_projects
from geoflow_ops.views_calendar import calendar_events
from geoflow_ops import views_dashboard


class OverviewTests(SimpleTestCase):
    def setUp(self):
        self.today = date(2026,10,19)
        self.projects = []
        self.states = {}
        for i, offset in enumerate([-1,0,30,31,50,51,None]):
            contract = Row(id=i, pk=i, end_date=self.today+timedelta(days=offset) if offset is not None else None)
            self.projects.append(Row(pk=i, contract=contract, status="active", end_date=contract.end_date))
            self.states[str(i)] = {'filter_key': 'active', 'is_complete': False}

    def test_boundaries_sort_missing_past_and_completed(self):
        params = {'ending_days':'30'}
        self.assertEqual([p.pk for p in filter_records(self.projects[::-1], self.states, params, projects=True, today=self.today)], [1,2])
        self.projects[2].status = 'complete'
        self.assertEqual([p.pk for p in filter_records(self.projects, self.states, {'ending_days':'50'}, projects=True, today=self.today)], [1,3,4])

    def test_project_date_and_status_are_independent_of_contract(self):
        self.projects[0].end_date = self.today
        self.projects[0].contract.end_date = self.today+timedelta(days=50)
        self.states['0'] = {'filter_key':'complete','is_complete':True}
        self.assertEqual(len(filter_records(self.projects[:1], self.states, {'ending_days':30}, projects=True,today=self.today)),1)
        self.projects[0].end_date = self.today+timedelta(days=50)
        self.assertEqual(len(filter_records(self.projects[:1], self.states, {'ending_days':30}, projects=True,today=self.today)),0)

    def test_contract_window_uses_edited_deadline_and_contract_completion(self):
        contracts = [project.contract for project in reversed(self.projects)]
        self.projects[0].contract.end_date = self.today + timedelta(days=10)
        self.projects[1].status = 'complete'
        self.states['2'] = {'filter_key': 'complete', 'is_complete': True}
        for days, expected in [(30, [1, 0]), (50, [1, 0, 3, 4])]:
            with self.subTest(days=days):
                rows = filter_records(contracts, self.states, {'ending_days': str(days)}, today=self.today)
                self.assertEqual([row.pk for row in rows], expected)

    def test_dashboard_contract_visibility_and_preview(self):
        contracts = [Row(id=i, pk=i, name=f'계약 {i}', end_date=self.today,
                         client=Row(name='발주 기관'), org_unit=Row(label='', name='본사'))
                     for i in range(6)]
        states = {str(c.id): {'filter_key': 'active', 'major_label': '수행', 'is_complete': False}
                  for c in contracts}
        request = RequestFactory().get('/')
        request.session = {}
        with patch.object(views_dashboard, 'require_tenant_context', return_value='tenant_a'), \
             patch.object(views_dashboard, 'visible_projects') as projects, \
             patch.object(views_dashboard, 'Contract') as model, \
             patch.object(views_dashboard, 'workflow_map', return_value=states), \
             patch.object(views_dashboard.timezone, 'localdate', return_value=self.today), \
             patch.object(views_dashboard, 'render', side_effect=lambda req, template, ctx: ctx):
            projects.return_value.only.return_value = []
            request.session['gf_perms'] = ['projects.view']
            self.assertFalse(views_dashboard.tenant_dashboard(request)['can_view_contracts'])
            model.objects.using.assert_not_called()

            request.session['gf_perms'] = ['contracts.view']
            model.objects.using.return_value.select_related.return_value.only.return_value = contracts
            ctx = views_dashboard.tenant_dashboard(request)
            model.objects.using.assert_called_once_with('tenant_a')
            self.assertTrue(ctx['can_view_contracts'])
            self.assertEqual(ctx['ending_count'], 6)
            self.assertEqual([row['id'] for row in ctx['ending_rows']], list(range(5)))
            self.assertEqual(ctx['ending_rows'][0], {
                'id': 0, 'name': '계약 0', 'client': '발주 기관', 'company': '본사',
                'end_date': self.today, 'days_left': 0, 'status_label': '수행',
            })

    def test_deadline_summary_requires_contract_permission_or_summary_role(self):
        request = RequestFactory().get('/')
        for role in ['tenant_admin', 'tenant_administrator', 'tenant-admin',
                     'manager', 'project_admin', 'project_manager', 'projectmanager', 'pm',
                     'project_coordinator', 'project_leader', 'worker',
                     'viewer', 'guest', 'central_admin', 'super_admin', '']:
            with self.subTest(role=role):
                request.session = {'gf_roles': [role]}
                self.assertEqual(can_view_ending_contracts(request), role in {
                    'tenant_admin', 'tenant_administrator', 'tenant-admin',
                    'project_admin', 'project_manager', 'projectmanager', 'pm'})
        request.session = {'gf_roles': ['tenant_admin']}
        request._gf_roles_cache = set()
        self.assertFalse(can_view_ending_contracts(request))
        request._gf_perms_cache = {'contracts.view'}
        self.assertTrue(can_view_ending_contracts(request))

    def test_admin_deadlines_use_current_tenant_and_expose_only_summary_fields(self):
        for role in ['tenant_admin', 'project_admin', 'project_manager', 'projectmanager', 'pm']:
            with self.subTest(role=role):
                request = RequestFactory().get('/', {'ending_days': '50', 'tenant': 'other_tenant'})
                request.session = {'gf_roles': [role], 'tenant_db_alias': 'tenant_a'}
                request.user = Row(is_authenticated=True)
                contracts = [Row(id=i, pk=i, name=f'계약 {i}', end_date=self.today,
                                 client=Row(name='발주처'), org_unit=Row(label='본사', name='회사'),
                                 amount='PRIVATE', attachments='PRIVATE') for i in range(7)]
                states = {str(c.id): {'major_label': '수행', 'is_complete': False} for c in contracts}
                states['0'] = {'major_label': '완료', 'is_complete': True}
                with patch('geoflow_ops.services.entity_access.current_db_alias', return_value='tenant_a'), \
                     patch.object(views_dashboard, 'visible_projects') as projects, \
                     patch.object(views_dashboard, 'Contract') as model, \
                     patch.object(views_dashboard, 'workflow_map', return_value=states), \
                     patch.object(views_dashboard.timezone, 'localdate', return_value=self.today), \
                     patch.object(views_dashboard, 'render', side_effect=lambda req, template, ctx: ctx):
                    projects.return_value.only.return_value = []
                    query = model.objects.using.return_value
                    query.filter.return_value.select_related.return_value.only.return_value = contracts
                    ctx = views_dashboard.tenant_dashboard(request)
                    model.objects.using.assert_called_once_with('tenant_a')
                    query.filter.assert_called_once_with(end_date__range=(self.today, self.today + timedelta(days=50)))
                    self.assertTrue(ctx['can_view_ending_contracts'])
                    self.assertFalse(ctx['can_view_contracts'])
                    self.assertEqual(ctx['cards'], [])
                    self.assertEqual(ctx['ending_count'], 6)
                    self.assertEqual([row['id'] for row in ctx['ending_rows']], [1, 2, 3, 4, 5])
                    self.assertEqual(set(ctx['ending_rows'][0]), {
                        'id', 'name', 'client', 'company', 'status_label', 'end_date', 'days_left'})
                    self.assertNotIn('PRIVATE', str(ctx))
                    self.assertNotIn('contracts.view', request.session.get('gf_perms', []))

    def test_admin_cannot_query_dashboard_with_missing_central_or_mismatched_tenant(self):
        for role in ['tenant_admin', 'project_admin', 'project_manager', 'projectmanager', 'pm']:
            with self.subTest(role=role):
                request = RequestFactory().get('/')
                for current, session_alias in [('default', 'default'), ('tenant_a', None), ('tenant_b', 'tenant_a')]:
                    with self.subTest(current=current, session=session_alias):
                        request.session = {'gf_roles': [role], 'tenant_db_alias': session_alias}
                        with patch('geoflow_ops.services.entity_access.current_db_alias', return_value=current), \
                             patch.object(views_dashboard, 'Contract') as model, \
                             patch.object(views_dashboard, 'visible_projects') as projects:
                            with self.assertRaises(PermissionDenied):
                                views_dashboard.tenant_dashboard(request)
                            model.objects.using.assert_not_called()
                            projects.assert_not_called()

    def test_admin_summary_does_not_authorize_contract_list_detail_or_json(self):
        for role in ['tenant_admin', 'project_admin', 'project_manager', 'projectmanager', 'pm']:
            with self.subTest(role=role):
                from geoflow_ops import security_views
                request = RequestFactory().get('/')
                request.user = Row(is_authenticated=True)
                request.session = {'gf_roles': [role], 'tenant_db_alias': 'tenant_a'}
                with patch('geoflow_ops.services.entity_access.current_db_alias', return_value='tenant_a'), \
                     patch.object(security_views, 'views_contracts') as views:
                    for handler, args in [(security_views.contract_list, ()),
                                          (security_views.contract_detail, (uuid4(),)),
                                          (security_views.contract_json, (uuid4(),))]:
                        with self.subTest(handler=handler.__name__), self.assertRaises(PermissionDenied):
                            handler(request, *args)
                    self.assertEqual(views.mock_calls, [])

    def test_actual_deadline_template_hides_links_but_keeps_summary(self):
        engine = Engine(dirs=[str(Path(__file__).parent / 'templates')], loaders=[
            ('django.template.loaders.locmem.Loader', {
                'geoflow_ops/base_tenant.html': '{% block content %}{% endblock %}'}),
            'django.template.loaders.filesystem.Loader',
        ], libraries={'static': 'django.templatetags.static',
                      'humanize': 'django.contrib.humanize.templatetags.humanize'})
        template = engine.get_template('geoflow_ops/home.html')
        context = {'today': self.today, 'days': 30, 'can_view_ending_contracts': True,
                   'ending_count': 1, 'ending_rows': [{'id': uuid4(), 'name': '종료예정 테스트 계약',
                   'client': '발주처', 'company': '계약회사', 'status_label': '수행',
                   'end_date': self.today, 'days_left': 0}]}
        with patch('django.urls.reverse', side_effect=lambda name, **kw: '/' + name + '/'):
            for allowed in [False, True]:
                with self.subTest(contracts_view=allowed):
                    html = template.render(Context({**context, 'can_view_contracts': allowed}))
                    self.assertIn('종료예정 테스트 계약', html)
                    for name in ['contract_detail', 'contract_list', '전체 보기']:
                        self.assertEqual(name in html, allowed)
            html = template.render(Context({**context, 'can_view_ending_contracts': False}))
            self.assertNotIn('종료예정 테스트 계약', html)

    def test_card_links_match_same_list_filter_without_merging_other_states(self):
        self.projects[1].status='pause'
        self.projects[2].status='complete'
        card=summary_card('프로젝트','/projects/',self.projects,self.states,projects=True)
        for metric in card['metrics']:
            if metric['url']:
                key=metric['url'].split('overview_status=')[1]
                self.assertEqual(metric['value'],len(filter_records(self.projects,self.states,{'overview_status':key},projects=True)))
        self.assertEqual([m['label'] for m in card['metrics']], ['전체', '진행', '완료'])
        self.assertEqual(card['other'],1)

    @patch('geoflow_ops.services.dashboard.Project')
    @patch('geoflow_ops.services.dashboard.project_access_policy')
    @patch('geoflow_ops.services.dashboard.gf_has_perm')
    def test_visibility_uses_current_alias_and_memberships(self, perm, policy, model):
        query=model.objects.using.return_value
        perm.return_value=False
        visible_projects(object(),'tenant_a')
        query.none.assert_called_once()
        policy.assert_not_called()
        perm.return_value=True
        policy.return_value.visible_project_ids.return_value=['allowed']
        visible_projects(object(),'tenant_b')
        model.objects.using.assert_called_with('tenant_b')
        query.filter.assert_called_with(pk__in=['allowed'])

    @patch('geoflow_ops.views_calendar.require_tenant_context',return_value='tenant_a')
    def test_invalid_month_rejected_before_query(self, context):
        request=RequestFactory().get('/calendar/events/',{'overview':'1','start':'2026-02-31','end':'2026-04-01'})
        request.user=Row(is_authenticated=True)
        self.assertEqual(calendar_events(request).status_code,400)

    def test_calendar_keeps_tenant_and_event_scope_and_hides_employee_ids(self):
        import json
        event = Row(id='event1', title='Allowed', event_type='work_report',
                    scope_type='project', scope_id='project1', stage='execution',
                    assignee_employee_id='private-employee', status='done',
                    due_at=self.today, occurred_at=self.today, payload={})
        denied = Row(**{**event.__dict__, 'id':'denied'})
        request = RequestFactory().get('/calendar/events/', {
            'overview':'1', 'start':'2026-10-01', 'end':'2026-11-01'})
        request.user=Row(is_authenticated=True)
        with patch('geoflow_ops.views_calendar.require_tenant_context', return_value='tenant_b'), \
             patch('geoflow_ops.views_calendar.ProcessEvent') as model, \
             patch('geoflow_ops.views_calendar.can_read_event', side_effect=lambda r,a,e:e.id=='event1') as access, \
             patch('geoflow_ops.views_calendar._display_policy_from_payload', return_value={'calendar_enabled':True,'end_at':None}), \
             patch('geoflow_ops.views_calendar.reverse', return_value='/project/'), \
             patch('geoflow_ops.views_calendar.Contract') as contracts, \
             patch('geoflow_ops.views_calendar.Project') as projects, \
             patch('geoflow_ops.views_calendar.gf_has_perm', return_value=False):
            model.objects.using.return_value.filter.return_value.exclude.return_value.order_by.return_value.__getitem__.return_value=[event,denied]
            contracts.objects.using.return_value.filter.return_value.values_list.return_value=[]
            projects.objects.using.return_value.filter.return_value.values_list.return_value=[('project1','Allowed project')]
            response=calendar_events(request)
            rows=json.loads(response.content)
            self.assertEqual([r['id'] for r in rows],['event1'])
            self.assertEqual(rows[0]['extendedProps']['assignee'],'열람 제한')
            self.assertNotIn('private-employee',response.content.decode())
            self.assertTrue(rows[0]['extendedProps']['history'])
            model.objects.using.assert_called_once_with('tenant_b')
            self.assertEqual(access.call_count,2)
            projects.objects.using.return_value.filter.assert_called_once_with(pk__in=['project1'])
            self.assertEqual(response['Cache-Control'],'private, no-store')


    def test_calendar_merges_bids_only_with_domain_permission(self):
        import json
        request=RequestFactory().get('/api/calendar/events/', {'overview':'1','start':'2026-11-01','end':'2026-12-01'})
        request.user=Row(is_authenticated=True)
        with patch('geoflow_ops.views_calendar.require_tenant_context',return_value='tenant_a'), \
             patch('geoflow_ops.views_calendar.ProcessEvent') as model, \
             patch('geoflow_ops.views_calendar.Contract'), patch('geoflow_ops.views_calendar.Project'), \
             patch('geoflow_ops.views_calendar.gf_has_perm',return_value=False) as permission, \
             patch('geoflow_ops.views_calendar.tenant_state.user_id',return_value='actor') as actor, \
             patch('geoflow_ops.views_calendar.bid_calendar.events',return_value=[{'id':'bid:one'}]) as bids:
            model.objects.using.return_value.filter.return_value.exclude.return_value.order_by.return_value.__getitem__.return_value=[]
            self.assertEqual(json.loads(calendar_events(request).content),[])
            bids.assert_not_called();actor.assert_not_called()
            permission.side_effect=lambda req,perm:perm=='contracts.view'
            self.assertEqual(json.loads(calendar_events(request).content),[{'id':'bid:one'}])
            bids.assert_called_once_with('tenant_a','actor',date(2026,11,1),date(2026,12,1))
