from flask import Flask, request, jsonify

from controllers import message_filter

app = Flask(__name__)


@app.route("/find_relevant", methods=["POST"])
def find_relevant():
    data = request.get_json()
    chat_id = data["chat_id"]
    message = data["message"]
    context = message_filter.find_relevant(chat_id, message)
    return jsonify(context)
