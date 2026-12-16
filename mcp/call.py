"""One CodeNodes tool call from a shell, through the MCP server.

    python mcp/call.py --tools                        every tool with its description
    python mcp/call.py status
    python mcp/call.py code_node '{"kind": "shape", "code": "...", "name": "Lamp"}'
    python mcp/call.py make @args.json                arguments from a file (easier for long code)
    python mcp/call.py render '{"samples": 32}' --image /tmp/look.png

For an assistant whose host has no MCP connection to CodeNodes (a sandbox, a script, a build),
and for trying a tool by hand. It starts the same server process an MCP client starts, speaks
the same protocol to it, and prints the tool's answer as JSON. Pictures a tool returns are saved
(--image path, else a temporary file) and their paths printed, so they can be opened and looked
at. Standard library only. Exit code: 0 when the tool answered, 1 when the call itself failed.
"""
import base64
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


class Server:
    def __init__(self):
        self.process = subprocess.Popen([sys.executable, os.path.join(HERE, "run_server.py")], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, text=True, encoding="utf-8")
        self.next = 0
        self.ask("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                "clientInfo": {"name": "codenodes-call", "version": "1"}})
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def send(self, message):
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def ask(self, method, params):
        self.next += 1
        self.send({"jsonrpc": "2.0", "id": self.next, "method": method, "params": params})
        while True:
            line = self.process.stdout.readline()
            if not line:
                raise RuntimeError("the MCP server stopped without answering")
            reply = json.loads(line)
            if reply.get("id") == self.next:
                if "error" in reply:
                    raise RuntimeError(reply["error"].get("message", "error"))
                return reply["result"]

    def close(self):
        try:
            self.process.stdin.close()
            self.process.wait(timeout=5)
        except Exception:
            self.process.kill()


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    image = None
    if "--image" in argv:
        at = argv.index("--image")
        image = argv[at + 1]
        argv = argv[:at] + argv[at + 2:]
    server = Server()
    try:
        if argv[0] == "--tools":
            for tool in server.ask("tools/list", {})["tools"]:
                inputs = tool.get("inputSchema", {}).get("properties", {})
                needed = set(tool.get("inputSchema", {}).get("required", []))
                args = ", ".join(name if name in needed else f"[{name}]" for name in inputs)
                print(f"{tool['name']}({args})\n    " + (tool.get("description") or "").strip().replace("\n", "\n    ") + "\n")
            return 0
        raw = argv[1] if len(argv) > 1 else "{}"
        if raw.startswith("@"):
            with open(raw[1:], encoding="utf-8") as fh:
                raw = fh.read()
        try:
            arguments = json.loads(raw)
        except ValueError as exc:
            print(json.dumps({"ok": False, "error": f"the arguments are not JSON ({exc})"}))
            return 1
        result = server.ask("tools/call", {"name": argv[0], "arguments": arguments})
        pictures = 0
        for part in result.get("content", []):
            if part.get("type") == "image":
                pictures += 1
                path = image if image and pictures == 1 else tempfile.mkstemp(prefix=f"codenodes_{argv[0]}_", suffix=".png")[1]
                with open(path, "wb") as fh:
                    fh.write(base64.b64decode(part["data"]))
                print(json.dumps({"image": os.path.abspath(path)}))
            else:
                print(part.get("text", ""))
        return 1 if result.get("isError") else 0
    except RuntimeError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1
    finally:
        server.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
