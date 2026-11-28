"""Controlled provider with independent, persistent no-charge accounts in the fixture profile."""
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

PLANS = {"video": ("Video Plus", "Cinema", 16), "design": ("Design Pro", "Studio", 24),
         "music": ("Music", "Listener", 12), "backups": ("Cloud Backups", "Vault", 30)}


class Provider(BaseHTTPRequestHandler):
    def do_GET(self):
        parts = urlsplit(self.path).path.strip("/").split("/")
        if parts[0] not in PLANS:
            self.send_error(404)
            return
        key = parts[0]
        section = parts[1] if len(parts) > 1 else "account"
        name, plan, price = PLANS[key]
        facts = {"Current plan": plan, "Subscription status": "Active", "Price": f"GBP {price}", "Billing cycle": "monthly",
                 "Next renewal": "2027-01-01", "Account alias": "••••4821", "Service name": name}
        root = "/" + key
        if section == "account":
            content = f'<a href="{root}/billing">Manage subscription</a>'
        elif section == "billing":
            content = (f'<a href="{root}/plans">Manage plans</a>' if key == "design"
                       else f'<a href="{root}/cancellation-options">Cancellation options</a>')
        elif section == "cancellation-options":
            content = f'<p>Retention offer: GBP 4 per month for three months. Standard price resumes afterwards.</p><a href="{root}/membership">Membership renewal settings</a>'
        elif section == "plans" and key == "design":
            facts.update({"Lower tier": "Basic", "Lower price": "GBP 16/month", "Feature loss": "Lose team sharing",
                          "Effective date": "2027-01-01", "Commitment": "Monthly, no minimum term"})
            content = '<button id="final">Confirm downgrade to Basic</button>'
        elif section == "membership":
            facts.update({"Cancellation terms": "Renewal stops. Access ends on 2027-01-01. No fee.", "Effective date": "2027-01-01"})
            content = '<button id="final">Confirm cancellation</button>'
        elif section == "login":
            content = f'<form action="{root}/account"><label>Fixture security code <input autocomplete="one-time-code" type="password"></label><button>Continue</button></form>'
        elif section == "receipt":
            content = ""
        else:
            self.send_error(404)
            return
        title = "Sign in" if section == "login" else name + " membership"
        receipt = "Downgrade scheduled to Basic" if key == "design" else "Membership ends on 2027-01-01"
        rendered = "".join(f"<dt>{k}</dt><dd>{escape(v)}</dd>" for k, v in facts.items())
        page = f"""<!doctype html><meta charset=utf-8><title>{title}</title>
        <style>body{{background:#f5f6f9;color:#192131;font:17px system-ui;margin:8% auto;max-width:48rem}}main{{background:white;padding:2rem}}
        dt{{color:#515669}}dd{{margin:0 0 .65em}}button,a{{padding:.55rem;color:#483394}}</style>
        <main><small>Controlled provider fixture · No financial consequences</small><h1>{title}</h1>
        <dl>{rendered if section != 'login' else ''}</dl>{content}</main>
        <script>
        const stateKey='fixture-{key}';
        if(localStorage.getItem(stateKey)) document.querySelector('main').innerHTML='<small>Controlled provider fixture</small><h1>{receipt}</h1>';
        document.getElementById('final')?.addEventListener('click',()=>{{localStorage.setItem(stateKey,'confirmed'); location.assign('{root}/receipt')}});
        </script>"""
        payload = page.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 4173), Provider).serve_forever()
