"""Loopback-only local launcher. No default credentials and no external email by default."""
import argparse,os,subprocess,sys,time,webbrowser
from pathlib import Path
from urllib.request import urlopen
ROOT=Path(__file__).resolve().parent

def run(*args):
    subprocess.run([sys.executable,str(ROOT/"manage.py"),*args],cwd=ROOT,check=True)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check",action="store_true",help="Run migration/seed/check/worker once, without opening a server")
    parser.add_argument("--setup-admin",action="store_true",help="Run normal interactive createsuperuser; no password is supplied")
    parser.add_argument("--port",type=int,default=8000)
    parser.add_argument("--no-browser",action="store_true")
    parser.add_argument("--smoke",action="store_true",help="Start server and worker, verify health, then stop both")
    args=parser.parse_args()
    if os.environ.get("DJANGO_DEBUG","1")!="1":
        parser.error("This launcher is local-preview only. Use a production WSGI server and deployment guide for DEBUG=0.")
    if not 1024<=args.port<=65535:
        parser.error("Choose an unprivileged port between 1024 and 65535")
    os.environ.setdefault("DJANGO_DEBUG","1")
    os.environ.setdefault("PUBLIC_BASE_URL",f"http://127.0.0.1:{args.port}")
    for command in [("check",),("migrate","--noinput"),("seed_content",),("setup_roles",)]:
        run(*command)
    if args.setup_admin:
        run("createsuperuser")
        return
    if args.check:
        run("process_outbox")
        run("launch_check")
        return
    # Refuse an already-used port, rather than silently attaching to another server.
    import socket
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1",args.port))
        except OSError:
            parser.error("Port already in use. Stop the existing local app or choose --port.")
    processes=[]
    try:
        worker=subprocess.Popen([sys.executable,"manage.py","process_outbox","--loop"],cwd=ROOT)
        processes.append(worker)
        server=subprocess.Popen([sys.executable,"manage.py","runserver",f"127.0.0.1:{args.port}","--noreload"],cwd=ROOT)
        processes.append(server)
        url=f"http://127.0.0.1:{args.port}"
        ready=False
        until=time.monotonic()+30
        while time.monotonic()<until:
            if server.poll() is not None or worker.poll() is not None:
                raise RuntimeError("Server or worker exited during startup; inspect output above.")
            try:
                with urlopen(url+"/health/",timeout=1) as response:
                    ready=response.read()==b"ok"
                if ready:
                    break
            except OSError:
                time.sleep(0.15)
        if not ready:
            raise RuntimeError("Local health check did not become ready.")
        print(f"LOCAL PREVIEW READY: {url} | worker running. Captured mail is NOT sent. Ctrl+C stops both.",flush=True)
        if args.smoke:
            print("SMOKE PASS: real HTTP health returned ok; server and worker started.",flush=True)
            return
        if not args.no_browser:
            webbrowser.open(url)
        while server.poll() is None and worker.poll() is None:
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("Stopping local app and email worker.",flush=True)
    finally:
        for process in reversed(processes):
            if process.poll() is None:
                process.terminate()
        for process in processes:
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

if __name__=="__main__":
    try:
        main()
    except (subprocess.CalledProcessError,RuntimeError) as exc:
        print(f"Local launcher stopped: {exc}",file=sys.stderr)
        sys.exit(1)
