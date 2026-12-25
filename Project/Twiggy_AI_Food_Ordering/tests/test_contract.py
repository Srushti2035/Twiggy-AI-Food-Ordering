"""Basic contract tests. Start backend first: pytest -q"""
import requests
BASE="http://localhost:8000"
def test_health(): assert requests.get(BASE+"/health").json()["status"]=="ok"
def test_eval_token_contract():
    r=requests.post(BASE+"/api/eval/token",json={"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500})
    assert r.status_code==200 and isinstance(r.json().get("token"),str)
def test_dataset_menu_id():
    r=requests.get(BASE+"/api/restaurants/R001/menu")
    assert r.status_code==200 and any(x["id"]=="D0001" for x in r.json()["dishes"])
