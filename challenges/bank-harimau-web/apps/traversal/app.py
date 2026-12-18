import os

from flask import Flask, abort, render_template, request, send_file

app = Flask(__name__)

DOCUMENTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "documents")


@app.route("/")
def index():
    files = []
    for f in sorted(os.listdir(DOCUMENTS_DIR)):
        path = os.path.join(DOCUMENTS_DIR, f)
        if os.path.isfile(path):
            size = os.path.getsize(path)
            files.append({"name": f, "size": _format_size(size)})
    return render_template("index.html", files=files)


@app.route("/about")
def about():
    return render_template("about.html")


@app.route("/shared")
def shared():
    return render_template("shared.html")


@app.route("/recent")
def recent():
    return render_template("recent.html")


@app.route("/download")
def download():
    filename = request.args.get("file", "")
    if not filename:
        abort(400)

    filename = filename.replace("../", "")

    filepath = os.path.join(DOCUMENTS_DIR, filename)
    if not os.path.isfile(filepath):
        abort(404)
    return send_file(filepath, as_attachment=True)


def _format_size(size_bytes):
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    else:
        return f"{size_bytes / (1024 * 1024):.1f} MB"


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080, debug=False)
