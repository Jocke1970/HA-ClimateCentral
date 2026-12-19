import base64,csv,importlib.util,json,tempfile
from pathlib import Path
root=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('writer',root/'packages/lyfco_12k_duo/lyfco_csv_writer.py'); mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
def payload(ts):
 return base64.b64encode(json.dumps({'timestamp':ts,'sample':{'fan':'high','flows':{'high':300},'model':'reference','outdoor':-2.5,'internal':20,'room':21,'inlet':15}}).encode()).decode()
with tempfile.TemporaryDirectory() as tmp:
 d=Path(tmp); old=d/'lyfco_12k_duo_telemetry.csv';old.write_text('legacy\n'); a=mod.append(payload('2026-12-31T23:59:00+01:00'),d);mod.append(payload('2026-12-31T23:59:59+01:00'),d);b=mod.append(payload('2027-01-01T00:00:00+01:00'),d)
 assert a.name.endswith('_v2_2026-12.csv') and b.name.endswith('_v2_2027-01.csv') and old.read_text()=='legacy\n'
 with a.open() as f: rows=list(csv.reader(f)); assert rows[0]==mod.FIELDS and len(rows)==3 and rows[1][18]=='reference'
 with b.open() as f: assert len(list(csv.reader(f)))==2
 b.write_text('wrong\n')
 try: mod.append(payload('2027-01-01T00:01:00+01:00'),d)
 except ValueError: pass
 else: raise AssertionError('header mismatch should fail')
 assert b.read_text()=='wrong\n'
print('PASS: month rollover, one header, no legacy overwrite, header mismatch guard.')
