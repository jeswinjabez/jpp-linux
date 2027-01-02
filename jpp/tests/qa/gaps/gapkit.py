"""For the checks in this folder: one line for each, good or BAD, and the results in a file.

Only for a server that you throw away afterwards:

    JPP_BREAK_THIS_MACHINE=yes python3 databases.py [part of a job's name]
"""
import json, os, re, sys, time, traceback
sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")]
if os.environ.get("JPP_BREAK_THIS_MACHINE") != "yes":
    sys.exit(__doc__)
import really
from really import do, undo, sh, works, soon, until_works, eq, has, read_text, write_text, person, gone
OUT=open(f"{os.environ.get('QA_OUT', '/tmp')}/gap-{os.path.basename(sys.argv[0])[:-3]}.jsonl","a")
ONLY=sys.argv[1:]
def ck(job, question, fn):
    if ONLY and not any(o in job for o in ONLY): return
    t=time.time(); ok,why=True,""
    try: fn()
    except AssertionError as e: ok,why=False,str(e)[-1500:] or traceback.format_exc()[-500:]
    except Exception as e: ok,why=False,f"{type(e).__name__}: {e} "+traceback.format_exc()[-900:]
    OUT.write(json.dumps(dict(job=job,q=question,ok=ok,why=why,s=round(time.time()-t,1)))+"\n"); OUT.flush()
    print("ok " if ok else "BAD",job,"|",question,"" if ok else "\n     "+why[-700:].replace("\n","\n     "),flush=True)
def maria(line,db=""): return sh(f"mariadb -NB {db}",data=line)
def pg(line,db="postgres",port=5432): return sh(f"cd /; runuser -u postgres -- psql -XAtq -p {port} {db}",data=line)
