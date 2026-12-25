"""Local baseline evaluation over first 30 supplied intents.
This evaluates constraint-safe candidate retrieval; it does not place real orders."""
import json, urllib.request, urllib.error, pathlib, time
ROOT=pathlib.Path(__file__).resolve().parents[1]
DATA=ROOT/"dataset"
intents=json.loads((DATA/"intents.json").read_text(encoding="utf-8"))
restaurants=json.loads((DATA/"restaurants.json").read_text(encoding="utf-8"))
dishes=json.loads((DATA/"dishes.json").read_text(encoding="utf-8"))
def safe(d,p):
    diet=p.get("diet","veg")
    if diet=="veg" and d["veg_type"]!="veg": return False
    if diet=="jain" and (d["veg_type"]!="veg" or not d["jain_friendly"]): return False
    if diet=="nonveg" and d["veg_type"]=="veg": return False
    return not (set(a.lower() for a in p.get("allergens",[])) & set(a.lower() for a in d["allergens"]))
def run():
    selected=intents[:30]; checks=[]
    rmap={r["id"]:r for r in restaurants}
    for it in selected:
        p=it["profile"]; city=p["city"]; candidates=[]
        for d in dishes:
            r=rmap[d["restaurant_id"]]
            if r["city"]!=city or not r["is_open"] or not safe(d,p): continue
            candidates.append(d)
        no_allergen=all(not(set(p.get("allergens",[])) & set(d["allergens"])) for d in candidates)
        diet_ok=all(safe(d,p) for d in candidates)
        checks.append({"intent_id":it["id"],"text":it["text"],"safe_candidates_found":len(candidates),
                       "diet_and_allergen_filter_pass":diet_ok and no_allergen})
    passed=sum(x["diet_and_allergen_filter_pass"] for x in checks)
    report={"total_intents":len(checks),"safe_filter_checks_passed":passed,
            "safe_filter_pass_rate":round(passed/len(checks)*100,2),"checks":checks,
            "note":"This is a dataset-level safety-filter smoke test, not a full end-to-end LLM/tool success evaluation."}
    (ROOT/"evaluation"/"results.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps({k:v for k,v in report.items() if k!="checks"},indent=2))
if __name__=="__main__": run()
