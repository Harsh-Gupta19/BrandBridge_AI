import argparse
from pathlib import Path
from . import core


def main():
 p=argparse.ArgumentParser(description='BrandBridge mDeBERTa Topic/Purpose classification')
 sub=p.add_subparsers(dest='command',required=True)
 gui=sub.add_parser('gui');gui.add_argument('--output-root',type=Path);gui.add_argument('--tab',choices=['classification','datasets'],default='classification')
 local=sub.add_parser('run-gui');local.add_argument('--output-root',type=Path);local.add_argument('--source',type=Path)
 split=sub.add_parser('split-gui');split.add_argument('--output-root',type=Path)
 prep=sub.add_parser('prepare')
 prep.add_argument('--source',required=True,type=Path);prep.add_argument('--output',required=True,type=Path)
 prep.add_argument('--dimensions',nargs='+',choices=['Topic','Purpose'],default=['Topic','Purpose'])
 prep.add_argument('--handles',nargs='*',default=[]);prep.add_argument('--post-ids',nargs='*',default=[])
 prep.add_argument('--limit',type=int);prep.add_argument('--seed',type=int,default=42)
 prep.add_argument('--topic-threshold',type=float,default=.5);prep.add_argument('--purpose-threshold',type=float,default=.5)
 prep.add_argument('--revision',default='main');prep.add_argument('--colab',action='store_true')
 run=sub.add_parser('run');run.add_argument('--bundle',required=True,type=Path);run.add_argument('--output',required=True,type=Path)
 run.add_argument('--device',choices=['cpu','mps','cuda'],default='cpu');run.add_argument('--batch-size',type=int,default=2);run.add_argument('--offline',action='store_true')
 imp=sub.add_parser('import');imp.add_argument('--bundle',required=True,type=Path);imp.add_argument('--zip',required=True,type=Path);imp.add_argument('--output',required=True,type=Path)
 db=sub.add_parser('db-save');db.add_argument('--folder',required=True,type=Path);db.add_argument('--operator',required=True)
 args=p.parse_args()
 try:
  if args.command=='db-save':
   from .storage import save_folder
   import json
   print(json.dumps(save_folder(args.folder,args.operator)),flush=True)
  elif args.command=='gui':
   from .workspace import launch
   launch(args.output_root,args.tab)
  elif args.command=='split-gui':
   from .split_workspace import launch
   launch(args.output_root)
  elif args.command=='run-gui':
   from .gui import launch
   launch(args.output_root,args.source)
  elif args.command=='prepare':
   bundle=core.prepare(args.source,args.dimensions,args.limit,args.seed,args.handles,args.post_ids,args.topic_threshold,args.purpose_threshold,args.revision)
   args.output.mkdir(parents=True,exist_ok=False)
   core.write_json(args.output/'bundle.json',bundle)
   if args.colab: print(core.export_notebook(bundle,args.output),flush=True)
   else: print(args.output/'bundle.json',flush=True)
  elif args.command=='run': core.infer(core.read_json(args.bundle),args.output,args.device,args.batch_size,args.offline)
  else: print(core.import_returned(args.bundle,args.zip,args.output),flush=True)
 except (ValueError,OSError,ImportError) as exc:
  p.exit(1,str(exc)+'\n')

if __name__=='__main__': main()
