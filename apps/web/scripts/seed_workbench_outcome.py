"""Seed one synthetic outcome in the dedicated M2 local integration database."""
from pathlib import Path
import os
import sys
from urllib.parse import urlsplit
from uuid import uuid4
import psycopg

root = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(root / 'services/api'), str(root / 'services/api/tests')]
from app.db import Database
from app.integrations.storage import CriterionRecord, PolicyRepository
from db_support import create

dsn = os.environ.get('HUICE_M2_TEST_DSN', '')
parsed = urlsplit(dsn)
if parsed.scheme not in ('postgres', 'postgresql') or parsed.hostname != '127.0.0.1' or parsed.port != 55432 or parsed.path != '/huice_m2_phase3_test':
    raise SystemExit('只允许专用回环数据库 127.0.0.1:55432/huice_m2_phase3_test。')
with psycopg.connect(dsn) as connection:
    if connection.execute("SELECT 1 FROM policy_version WHERE title = %s", ('合成联调：待遇逻辑树',)).fetchone():
        raise SystemExit('待遇测试政策已存在，不重复导入。')
db = Database(dsn)
try:
    repo = PolicyRepository(db, cursor_secret='isolated-pr98')
    draft = create(repo, version='v1', title='合成联调：待遇逻辑树', region='CN', issuer='合成测试机构', type='grant')
    source = draft.sources[0]
    span = {'sourceId': str(source.id), 'sourceUrl': source.source_url, 'sourceVersion': 'v1', 'page': None, 'section': '合成演示条款', 'quote': source.text, 'textHash': source.content_hash}
    criterion_id = uuid4()
    criterion = CriterionRecord(id=criterion_id, title='合成所得额门槛', expression={'op': 'compare', 'factKey': 'taxableIncome', 'period': 'assessment', 'comparator': 'gte', 'value': '10000', 'unit': 'CNY'}, spans=[span], review_finding='none', validation_status='passed')
    outcome = {'outcomeId': str(uuid4()), 'title': '合成资金待遇', 'description': '测试待遇关联，不是真实政策', 'outcomeType': 'funding', 'when': {'all': [str(criterion_id)], 'any': [], 'none': []}, 'sourceSpans': [span], 'reviewFinding': 'none', 'validationStatus': 'passed', 'benefitAmount': '10000', 'benefitCap': '20000'}
    saved = repo.save_criteria(policy_id=draft.id, version='v1', expected_revision=draft.revision, criteria=[criterion], findings=[], outcomes=[outcome], status='pending_review', trace_id=str(uuid4()))
    result = repo.publish(policy_id=draft.id, version='v1', expected_revision=saved.revision, trace_id=str(uuid4()))
    print('Synthetic outcome policy created:', result.id)
finally:
    db.close()
