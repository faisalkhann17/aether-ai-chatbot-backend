"""
diagnose_jwt.py — Standalone JWT/JWKS diagnostic tool.

Run this from inside your backend's venv, in the `backend/` directory
(so it can find your .env file):

    python diagnose_jwt.py "PASTE_YOUR_ACCESS_TOKEN_HERE"

How to get a fresh access token:
  1. Log into your app in the browser.
  2. Open DevTools -> Network tab.
  3. Click any request to /api/conversations or /api/auth/me.
  4. Copy the value after "Bearer " in the Authorization request header.
  5. Paste it as the argument to this script (in quotes).

This script bypasses the app's exception handling entirely so you see the
REAL underlying error with a full traceback, instead of the generic
"Invalid token. Please log in again." message the API returns to the
frontend.
"""

import sys
import os
import json
import base64

if len(sys.argv) != 2:
    print("Usage: python diagnose_jwt.py \"<your_access_token>\"")
    sys.exit(1)

token = sys.argv[1].strip()

# ── Load .env the same way the app does ────────────────────────────────────
try:
    from dotenv import load_dotenv
    load_dotenv(".env")
except ImportError:
    # pydantic-settings doesn't strictly need python-dotenv to be imported
    # separately, but just in case it's not installed, parse .env manually.
    if os.path.exists(".env"):
        with open(".env") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())

supabase_url = os.environ.get("SUPABASE_URL", "").rstrip("/")
jwt_secret = os.environ.get("JWT_SECRET")

print("=" * 70)
print("STEP 0 — Config check")
print("=" * 70)
print(f"SUPABASE_URL from .env : {supabase_url!r}")
print(f"JWT_SECRET configured  : {'yes' if jwt_secret else 'NO (none set)'}")
if not supabase_url:
    print("\n❌ SUPABASE_URL is empty or missing from .env — fix this first.")
    sys.exit(1)

jwks_url = f"{supabase_url}/auth/v1/.well-known/jwks.json"
print(f"JWKS URL to be used     : {jwks_url}")

# ── Step 1: decode the token WITHOUT verifying anything ────────────────────
print("\n" + "=" * 70)
print("STEP 1 — Token contents (unverified)")
print("=" * 70)

import jwt as pyjwt

try:
    header = pyjwt.get_unverified_header(token)
    print("Header:", json.dumps(header, indent=2))
except Exception as e:
    print(f"❌ Could not even parse the token header: {e!r}")
    print("   -> The token you pasted is probably malformed/truncated.")
    sys.exit(1)

try:
    # decode without verifying signature/expiry just to see the claims
    payload = pyjwt.decode(token, options={"verify_signature": False})
    print("\nPayload (unverified):", json.dumps(payload, indent=2, default=str))
    import time
    exp = payload.get("exp")
    if exp:
        remaining = exp - time.time()
        print(f"\nToken expires in: {remaining:.0f} seconds "
              f"({'ALREADY EXPIRED' if remaining < 0 else 'still valid'})")
except Exception as e:
    print(f"❌ Could not decode payload: {e!r}")

alg = header.get("alg")
kid = header.get("kid")
print(f"\n-> alg = {alg!r}, kid = {kid!r}")

# ── Step 2: fetch the real JWKS from Supabase ───────────────────────────────
print("\n" + "=" * 70)
print("STEP 2 — Fetching JWKS from Supabase")
print("=" * 70)

import httpx

try:
    resp = httpx.get(jwks_url, timeout=10.0)
    print(f"HTTP status: {resp.status_code}")
    if resp.status_code != 200:
        print(f"❌ JWKS endpoint did not return 200. Body: {resp.text[:500]}")
        print("   -> Possible causes: wrong SUPABASE_URL, project doesn't expose")
        print("      JWKS (still on legacy-only HS256 secret), or network/firewall issue.")
        sys.exit(1)
    jwks_data = resp.json()
    keys = jwks_data.get("keys", [])
    print(f"Number of keys in JWKS: {len(keys)}")
    for k in keys:
        print(f"  - kid={k.get('kid')!r}  kty={k.get('kty')!r}  alg={k.get('alg')!r}  crv={k.get('crv', '')!r}")

    if not keys:
        print("\n❌ JWKS returned ZERO keys. This Supabase project likely does NOT")
        print("   have asymmetric signing keys enabled — it's still using the legacy")
        print("   static HS256 secret. In that case, set JWT_SECRET in your .env to")
        print("   the value from Supabase Dashboard -> Project Settings -> API -> JWT Secret.")
        sys.exit(1)

    matching = [k for k in keys if k.get("kid") == kid]
    if not matching:
        print(f"\n❌ MISMATCH: token's kid={kid!r} was NOT found in the JWKS keyset above.")
        print("   This is the actual root cause. Common reasons:")
        print("   1. SUPABASE_URL in your backend .env points to a DIFFERENT Supabase")
        print("      project than the one your frontend's NEXT_PUBLIC_SUPABASE_URL uses.")
        print("   2. Supabase recently rotated keys and this token was issued under")
        print("      the OLD key — log out and back in to get a token signed with a")
        print("      currently-published key.")
    else:
        print(f"\n✅ Found matching key for kid={kid!r} in the JWKS.")

except Exception as e:
    print(f"❌ Failed to fetch/parse JWKS: {e!r}")
    sys.exit(1)

# ── Step 3: attempt FULL verification, with the real exception surfaced ────
print("\n" + "=" * 70)
print("STEP 3 — Full verification attempt (real exception, if any)")
print("=" * 70)

from jwt import PyJWKClient

try:
    jwks_client = PyJWKClient(jwks_url, cache_keys=True, lifespan=3600)
    signing_key = jwks_client.get_signing_key_from_jwt(token)
    print(f"Resolved signing key for kid={signing_key.key_id!r}")

    verified_payload = pyjwt.decode(
        token,
        signing_key.key,
        algorithms=["ES256", "RS256"],
        options={"verify_aud": False},
    )
    print("\n✅✅✅ SUCCESS — token verifies correctly against the live JWKS.")
    print("Verified payload:", json.dumps(verified_payload, indent=2, default=str))
    print("\nIf this succeeds but your running FastAPI server still rejects the")
    print("token, your server is NOT running the updated security.py — check for:")
    print("  - a second/old .venv that uvicorn is actually using")
    print("  - uvicorn not having been fully restarted (kill it completely, don't")
    print("    rely on --reload)")
    print("  - the file not actually being saved/overwritten on disk")

except Exception as e:
    print(f"\n❌ Verification FAILED with: {type(e).__name__}: {e}")
    import traceback
    traceback.print_exc()
