import urllib.request
import json
import time

BASE_URL = "http://localhost:8000"

def make_request(url, method="GET", data=None, headers=None):
    if headers is None:
        headers = {}
    req_data = None
    if data is not None:
        req_data = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"
    
    req = urllib.request.Request(url, data=req_data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))

def test_flow():
    print("1. Fetching portfolio 1 summary...")
    status, summary = make_request(f"{BASE_URL}/api/portfolio/1/summary")
    print(f"Status: {status}, Response: {summary}")
    assert status == 200
    assert "total_trades" in summary

    print("\n2. Executing a new trade...")
    trade_data = {
        "ticker": "AAPL",
        "side": "buy",
        "amount": 15.0,
        "price": 175.50
    }
    status, trade = make_request(f"{BASE_URL}/api/portfolio/1/trade", method="POST", data=trade_data)
    print(f"Status: {status}, Response: {trade}")
    assert status == 201
    trade_id = trade["id"]

    print(f"\n3. Waiting 6 seconds for background audit flush (interval is 5s)...")
    time.sleep(6)

    print(f"\n4. Fetching audit logs for trade {trade_id}...")
    status, logs = make_request(f"{BASE_URL}/api/audit/{trade_id}")
    print(f"Status: {status}, Response: {logs}")
    assert status == 200
    assert len(logs) > 0
    assert logs[0]["event_type"] == "TRADE_EXECUTED"

    print("\n5. Verifying audit trail via verification endpoint...")
    status, verification = make_request(f"{BASE_URL}/api/audit/{trade_id}/verify")
    print(f"Status: {status}, Response: {verification}")
    assert status == 200
    assert verification["verified"] is True

    print("\n6. Fetching compliance report...")
    # Today's date range
    today = time.strftime("%Y-%m-%d")
    status, report = make_request(f"{BASE_URL}/api/compliance/report?start_date={today}&end_date={today}")
    print(f"Status: {status}, Response: {report}")
    assert status == 200
    assert report["total_trades"] >= 1

    print("\nALL API FLOW TESTS PASSED SUCCESSFULLY!")

if __name__ == "__main__":
    test_flow()
