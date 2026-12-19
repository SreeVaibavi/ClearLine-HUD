import sys, webbrowser, threading, time
import uvicorn

if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    threading.Thread(target=lambda: (time.sleep(2.0), webbrowser.open(f"http://127.0.0.1:{port}")), daemon=True).start()
    uvicorn.run("backend.main:app", host="127.0.0.1", port=port, log_level="warning")
