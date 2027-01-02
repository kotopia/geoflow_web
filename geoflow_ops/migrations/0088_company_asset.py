
import django.core.validators
import django.db.models.deletion
import uuid
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('webgisapp', '0050_company_workspace_details'),
    ]

    operations = [
        migrations.CreateModel(
            name='CompanyAsset',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('company', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='webgisapp.myorgunit')),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('kind', models.CharField(choices=[('equipment', '장비'), ('vehicle', '차량')], default='equipment', max_length=12, verbose_name='구분')),
                ('name', models.CharField(max_length=120, verbose_name='명칭')),
                ('identifier', models.CharField(max_length=100, verbose_name='식별번호')),
                ('model', models.CharField(blank=True, max_length=100, verbose_name='모델명')),
                ('specification', models.CharField(blank=True, max_length=200, verbose_name='규격')),
                ('grade', models.CharField(blank=True, max_length=80, verbose_name='등급')),
                ('model_year', models.PositiveSmallIntegerField(blank=True, null=True, validators=[django.core.validators.MinValueValidator(1000), django.core.validators.MaxValueValidator(9999)], verbose_name='연식')),
                ('ownership', models.CharField(choices=[('owned', '자체 보유'), ('lease', '리스'), ('rental', '렌트'), ('hire', '임차')], default='owned', max_length=12, verbose_name='보유 형태')),
                ('manager', models.CharField(blank=True, max_length=100, verbose_name='관리 담당자')),
                ('acquired_on', models.DateField(blank=True, null=True, verbose_name='취득일')),
                ('cost', models.DecimalField(blank=True, decimal_places=0, max_digits=18, null=True, validators=[django.core.validators.MinValueValidator(0)], verbose_name='취득금액 (원)')),
                ('status', models.CharField(choices=[('active', '사용 중'), ('service', '점검 중'), ('stored', '보관 중')], default='active', max_length=12, verbose_name='사용 상태')),
                ('verified_on', models.DateField(blank=True, null=True, verbose_name='검정일')),
                ('verification_until', models.DateField(blank=True, null=True, verbose_name='검정 만료일')),
                ('inspection_until', models.DateField(blank=True, null=True, verbose_name='정기검사 만료일')),
                ('insurance_until', models.DateField(blank=True, null=True, verbose_name='보험 만료일')),
            ],
            options={
                'db_table': '"ops"."company_asset"',
                'abstract': False,
                'constraints': [models.UniqueConstraint(fields=('company', 'kind', 'identifier'), name='company_asset_identifier')],
                'indexes': [],
            },
        ),
    ]
