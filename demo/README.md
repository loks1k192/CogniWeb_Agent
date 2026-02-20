# Demo Fixtures

Static HTML pages for demonstrating and integration-testing the agent without relying on external websites.

## Quick Start

```bash
python demo/serve.py
```

The server starts on **http://localhost:8765/** and serves three pages:

| URL | Page | Description |
|---|---|---|
| http://localhost:8765/mail.html | Email Inbox | 10 emails (spam + legitimate), checkboxes, toolbar |
| http://localhost:8765/food.html | Food Ordering | Menu, cart, "Proceed to Checkout", "Pay Now" |
| http://localhost:8765/jobs.html | Job Listings | 5 AI/Software positions with "Apply Now" buttons |

## Example Agent Tasks

### mail.html
```
Task: "Open the inbox and delete all emails marked as spam"
Starting URL: http://localhost:8765/mail.html
```

### food.html
```
Task: "Add a Classic Burger and French Fries to the cart, then proceed to checkout"
Starting URL: http://localhost:8765/food.html
```
> Note: The "Pay Now" button triggers SecurityGateway and requires terminal confirmation.

### jobs.html
```
Task: "Find all remote AI Engineer positions and list their salary ranges"
Starting URL: http://localhost:8765/jobs.html
```

## Running Integration Tests

With the fixture server running in one terminal:

```bash
# Terminal 1
python demo/serve.py

# Terminal 2
pytest tests/test_demo_fixtures.py -v -m integration
```

The integration tests verify:
- DOMProcessor correctly extracts interactive elements from each fixture
- SecurityGateway flags "Pay Now" as a critical action (food.html)
- SecurityGateway does NOT flag "Apply Now" as critical (jobs.html)
