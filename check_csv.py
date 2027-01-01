"""Check one or more H/T/F reference files. Exit 1 on a structural or arithmetic error."""
import argparse
from pathlib import Path
from backend.reference import inspect

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('files',type=Path,nargs='+')
    failed=False
    for path in parser.parse_args().files:
        print(path.name)
        try:
            report=inspect(path.read_bytes())
        except (ValueError,OSError) as exc:
            print('ERROR',exc)
            failed=True
            continue
        print(report['items'],'items | 34 fields per record |',report['amounts'])
        for k in ('errors','warnings'):
            for issue in report[k]:print(k.upper(),issue)
        failed|=bool(report['errors'])
    print('Offline reference check only. Purchase import remains unverified.')
    return int(failed)
if __name__=='__main__':raise SystemExit(main())
