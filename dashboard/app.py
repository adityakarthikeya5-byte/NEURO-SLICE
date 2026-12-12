from pathlib import Path
from data import get_results,get_replay
try:
    from flask import Flask, render_template, jsonify, request
except ImportError:
    Flask=None
if Flask:
    app=Flask(__name__)
    @app.route('/')
    def home(): return render_template('index.html')
    @app.route('/api/results')
    def results(): return jsonify(get_results())
    @app.route('/api/replay')
    def replay():
        try: return jsonify(get_replay(request.args.get('policy','fixed')))
        except ValueError as e: return jsonify(error=str(e)),400
    @app.route('/api/status')
    def status(): return jsonify(server='Online',sumo='Recorded data',transformer='Saved evaluation',ppo='Saved evaluation',ns3='Recorded trace',qnx='Recorded QNX guest results')
else:
    # Dependency-free local viewer; uses the same data functions as Flask.
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
    from urllib.parse import urlsplit,parse_qs
    import json
    class Handler(SimpleHTTPRequestHandler):
        def __init__(self,*a,**kw): super().__init__(*a,directory=str(Path(__file__).resolve().parent),**kw)
        def do_GET(self):
            u=urlsplit(self.path)
            if u.path in ('/api/results','/api/replay','/api/status'):
                try:
                    d=get_results() if u.path=='/api/results' else get_replay(parse_qs(u.query).get('policy',['fixed'])[0]) if u.path=='/api/replay' else {'server':'Online'}
                    status=200
                except ValueError as e: d={'error':str(e)}; status=400
                b=json.dumps(d,allow_nan=False).encode(); self.send_response(status); self.send_header('Content-Type','application/json'); self.send_header('Content-Length',str(len(b))); self.end_headers(); self.wfile.write(b); return
            if u.path=='/': self.path='/templates/index.html'
            elif not u.path.startswith('/static/'): self.send_error(404); return
            super().do_GET()
if __name__=='__main__':
    if Flask: app.run(host='127.0.0.1',port=5050)
    else:
        print('Local dashboard: http://127.0.0.1:5050 (standard-library server)',flush=True)
        ThreadingHTTPServer(('127.0.0.1',5050),Handler).serve_forever()
