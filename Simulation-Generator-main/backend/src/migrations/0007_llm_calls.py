from tortoise import migrations
from tortoise.migrations import operations as ops
from tortoise.fields.base import OnDelete
from uuid import uuid4
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0006_auto_20260801_2338')]

    initial = False

    operations = [
        ops.CreateModel(
            name='LLMCall',
            fields=[
                ('id', fields.UUIDField(primary_key=True, default=uuid4, unique=True, db_index=True)),
                ('job', fields.ForeignKeyField('models.GenerationJob', source_field='job_id', db_constraint=True, to_field='id', related_name='llm_calls', on_delete=OnDelete.CASCADE)),
                ('purpose', fields.CharField(max_length=64)),
                ('provider', fields.CharField(max_length=32)),
                ('model', fields.CharField(max_length=128)),
                ('attempt', fields.IntField()),
                ('outcome', fields.CharField(max_length=32)),
                ('finish_reason', fields.CharField(null=True, max_length=32)),
                ('prompt_tokens', fields.IntField(null=True)),
                ('cached_prompt_tokens', fields.IntField(null=True)),
                ('completion_tokens', fields.IntField(null=True)),
                ('reasoning_tokens', fields.IntField(null=True)),
                ('total_tokens', fields.IntField(null=True)),
                ('latency_ms', fields.IntField()),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
            ],
            options={'table': 'llm_calls', 'app': 'models', 'pk_attr': 'id', 'table_description': 'One billed model call made on behalf of a job — append-only.'},
            bases=['Model'],
        ),
    ]
