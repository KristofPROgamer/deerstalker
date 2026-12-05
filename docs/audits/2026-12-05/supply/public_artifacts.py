"""Verify public distribution metadata and the vendor ZIP; request public fixed URLs only."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import urllib.request

OUT=Path(__file__).resolve().parent
profiles=[json.loads((OUT/f"profile-{v}.json").read_text()) for v in ("311","314")]
def release(row):
    (package,version), expected=row
    url=f"https://pypi.org/pypi/{package}/{version}/json"
    data={"name":package,"version":version,"url":url}
    try:
        with urllib.request.urlopen(url,timeout=12) as res: meta=json.load(res)
        published={r["digests"]["sha256"] for r in meta["urls"]}
        data.update(verified_profile_hashes={p:h in published for p,h in expected.items()},
                    advisory_groups=[{"id":a["id"],"aliases":a.get("aliases",[]),"fixed_in":a.get("fixed_in",[]),
                                      "link":a.get("link")} for a in meta.get("vulnerabilities",[]) if not a.get("withdrawn")])
    except Exception as e: data["error"]=str(e)
    return data
def main():
    url="https://www.sqlite.org/2026/sqlite-dll-win-x64-3540100.zip"
    receipt={"time_utc":datetime.now(timezone.utc).isoformat(),"vendor_zip":{"url":url}}
    try:
        with urllib.request.urlopen(url,timeout=20) as res: data=res.read(4194304)
        receipt["vendor_zip"].update(length=len(data),sha3_256=hashlib.sha3_256(data).hexdigest(),
                                      agrees_with_installer=hashlib.sha3_256(data).hexdigest()==profiles[0]["sqlite"]["zip_sha3"])
    except Exception as e:receipt["vendor_zip"]["error"]=str(e)
    inventories={}
    for profile, inventory in zip(("311","314"),profiles):
        for item in inventory["app_lock"]+inventory["build_lock"]:
            inventories.setdefault((item["package"],item["expected"]),{})[profile]=item["sha256"]
    with ThreadPoolExecutor(max_workers=5) as pool:receipt["releases"]=list(pool.map(release,sorted(inventories.items())))
    output=OUT/("public-artifacts.json" if "error" not in receipt["vendor_zip"] else "public-artifacts-network-incomplete.json")
    output.write_text(json.dumps(receipt,indent=2),encoding="utf-8")
    print(output.name,len(receipt["releases"]),"release errors",sum("error" in i for i in receipt["releases"]),receipt["vendor_zip"])
    return int(any("error" in i for i in [*receipt["releases"],receipt["vendor_zip"]]))
if __name__=="__main__":raise SystemExit(main())
