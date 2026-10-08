"""Transaction and audit invariants exercised on isolated SQLite, not user's DB."""
import copy
import sys
import types
import unittest
from unittest.mock import patch
import sqlalchemy as sa
from sqlalchemy.orm import DeclarativeBase, Session
from . import tests as portable_tests
from . import core

class StorageTests(portable_tests.PortableTests):
 @classmethod
 def setUpClass(cls):
  # Self-contained test Base avoids importing the user's full marketplace models.
  class Base(DeclarativeBase):pass
  base=types.ModuleType('app.database.base');base.Base=Base
  cls.modules=patch.dict(sys.modules,{'app':types.ModuleType('app'),'app.database':types.ModuleType('app.database'),'app.database.base':base})
  cls.modules.start()
  from .models import Configuration,Run,Item,Score
  cls.models=(Configuration,Run,Item,Score);cls.base=Base
 @classmethod
 def tearDownClass(cls):cls.modules.stop()
 def setUp(self):
  super().setUp()
  self.engine=sa.create_engine('sqlite:///:memory:')
  self.base.metadata.create_all(self.engine)
 def tearDown(self):
  self.engine.dispose();super().tearDown()
 def counts(self):
  with Session(self.engine) as s:return [s.scalar(sa.select(sa.func.count()).select_from(m)) for m in self.models]
 def test_idempotence_configuration_reuse_and_new_execution(self):
  from .storage import store
  r=self.result();first=store(self.engine,self.bundle,r,'Tester')
  counts=self.counts();self.assertEqual(counts[:3],[1,1,3]);self.assertGreater(counts[3],0)
  self.assertTrue(store(self.engine,self.bundle,r,'Tester')['reused']);self.assertEqual(self.counts(),counts)
  second=copy.deepcopy(r);second['inference_run_id']='22222222-2222-4222-8222-222222222222'
  saved=store(self.engine,self.bundle,second,'Tester')
  self.assertEqual(saved['configuration_id'],first['configuration_id']);self.assertEqual(self.counts()[:3],[1,2,6])
 def test_conflicting_same_run_cannot_overwrite(self):
  from .storage import store
  r=self.result();store(self.engine,self.bundle,r,'Tester');before=self.counts()
  changed=copy.deepcopy(r);changed['extra_metadata']='changed'
  with self.assertRaises(ValueError):store(self.engine,self.bundle,changed,'Tester')
  self.assertEqual(self.counts(),before)
 def test_atomic_rollback_on_mid_import_failure(self):
  from .storage import store
  class ForcedFailure(Exception):pass
  def fail(mapper,connection,target):raise ForcedFailure()
  sa.event.listen(self.models[3],'before_insert',fail)
  try:
   with self.assertRaises(ForcedFailure):store(self.engine,self.bundle,self.result(),'Tester')
  finally:sa.event.remove(self.models[3],'before_insert',fail)
  self.assertEqual(self.counts(),[0,0,0,0])
 def test_bad_revision_rejected_before_write(self):
  from .storage import store
  result=self.result();result['revision_resolved']='main'
  with self.assertRaises(ValueError):store(self.engine,self.bundle,result,'Tester')
  self.assertEqual(self.counts(),[0,0,0,0])

if __name__=='__main__':unittest.main()
