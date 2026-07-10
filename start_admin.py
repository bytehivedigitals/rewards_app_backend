"""Start the admin panel Vite dev server as a persistent subprocess."""
import subprocess
import time
import sys
import os

# Change to admin directory
admin_dir = os.path.join(os.path.dirname(__file__), '..', 'admin')
os.chdir(admin_dir)

print(f"Starting admin Vite dev server in {os.getcwd()}...")
print(f"Connecting to backend at: https://upahaar-backend.vercel.app/api/v1")

proc = subprocess.Popen(
    ["npx", "vite", "--host", "0.0.0.0", "--port", "5173", "--no-open"],
    stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT,
    text=True,
)

# Wait for server to be ready
time.sleep(8)

# Check if process is alive
if proc.poll() is None:
    print(f"\n✅ Admin panel is running!")
    print(f"   Process PID: {proc.pid}")
    print(f"   URL: http://localhost:5173")
    print(f"\n   Login with: admin@upahaar.app / Admin@123456")
    print(f"\n   (Press Ctrl+C to stop)")
    sys.stdout.flush()
    # Keep running
    for line in proc.stdout:
        print(line, end='')
        sys.stdout.flush()
else:
    print(f"\n❌ Process exited with code {proc.returncode}")
    stdout, _ = proc.communicate()
    print(stdout)
    sys.exit(1)
