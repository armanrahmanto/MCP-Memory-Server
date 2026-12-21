"""Local OAuth provisioning for Gmail send-only. Run interactively over SSH."""
import argparse
import json
import os
import stat
from pathlib import Path
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPE="https://www.googleapis.com/auth/gmail.send"

def main():
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--directory",type=Path,required=True)
    p.add_argument("--port",type=int,default=8766)
    a=p.parse_args()
    if os.geteuid()==0:
        p.error("Use a non-root account")
    root=a.directory.resolve(strict=True)
    st=root.stat()
    if not root.is_dir() or st.st_uid!=os.geteuid() or st.st_mode & 0o077:
        p.error("Private owned directory required")
    fd=os.open(root/"client.json",os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or st.st_mode & 0o077:
            p.error("Private client file required")
        raw=f.read(32769)
    if len(raw)>32768:
        p.error("Client file too large")
    config=json.loads(raw)
    if "installed" not in config:
        p.error("Desktop OAuth client required")
    if (root/"token.json").exists():
        p.error("Token already exists; do not overwrite")
    flow=InstalledAppFlow.from_client_config(config,[SCOPE],autogenerate_code_verifier=True)
    creds=flow.run_local_server(host="127.0.0.1",port=a.port,open_browser=False,
        access_type="offline",prompt="consent",timeout_seconds=300,
        authorization_prompt_message="Open this URL in your own browser:\n{url}",
        success_message="Authorization received. Return to SSH.")
    if not creds.refresh_token or set(creds.granted_scopes or creds.scopes or [])!={SCOPE}:
        p.error("Missing refresh token or unexpected scope")
    fd=os.open(root/"token.json",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"w") as f:
        f.write(creds.to_json())
    print("Token saved privately. No email sent.")

if __name__=="__main__":
    main()
