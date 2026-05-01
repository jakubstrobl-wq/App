import json
import csv
import io
import base64
from flask import Flask, render_template, request, jsonify, Response
import anthropic

app = Flask(__name__)

EXTRACTION_PROMPT = """You are an expert invoice parser. Extract ALL data from the invoice provided and return it as valid JSON with exactly this structure (use null for missing fields, never omit keys):

{
  "vendor": {
    "name": "",
    "address": "",
    "phone": "",
    "email": "",
    "website": ""
  },
  "customer": {
    "name": "",
    "address": "",
    "phone": "",
    "email": ""
  },
  "invoice": {
    "number": "",
    "date": "",
    "due_date": "",
    "po_number": "",
    "currency": ""
  },
  "line_items": [
    {
      "description": "",
      "quantity": 0,
      "unit": "",
      "unit_price": 0,
      "total": 0
    }
  ],
  "totals": {
    "subtotal": 0,
    "discount": 0,
    "tax_rate": "",
    "tax": 0,
    "shipping": 0,
    "total": 0
  },
  "payment": {
    "method": "",
    "terms": "",
    "bank_account": "",
    "notes": ""
  }
}

Return ONLY the JSON object, no markdown, no explanation."""


def call_claude(api_key: str, text: str | None, image_b64: str | None, media_type: str | None) -> dict:
    client = anthropic.Anthropic(api_key=api_key)

    content: list = []
    if image_b64:
        content.append({
            "type": "image",
            "source": {"type": "base64", "media_type": media_type, "data": image_b64},
        })
        content.append({"type": "text", "text": EXTRACTION_PROMPT})
    else:
        content.append({"type": "text", "text": f"{EXTRACTION_PROMPT}\n\nInvoice:\n{text}"})

    message = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=2048,
        messages=[{"role": "user", "content": content}],
    )

    raw = message.content[0].text.strip()
    # Strip markdown code fences if present
    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]
    return json.loads(raw)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/extract")
def extract_page():
    return render_template("extract.html")


@app.route("/api/extract", methods=["POST"])
def extract():
    api_key = request.form.get("api_key", "").strip()
    text = request.form.get("text", "").strip()
    file = request.files.get("file")

    if not api_key:
        return jsonify({"error": "Anthropic API key is required."}), 400

    image_b64 = None
    media_type = None

    if file and file.filename:
        raw_bytes = file.read()
        mt = file.content_type or "image/png"
        if mt == "application/pdf" or file.filename.lower().endswith(".pdf"):
            return jsonify({"error": "PDF upload is not supported yet. Please copy-paste the invoice text instead."}), 400
        image_b64 = base64.standard_b64encode(raw_bytes).decode("utf-8")
        media_type = mt
    elif not text:
        return jsonify({"error": "Provide invoice text or upload an image."}), 400

    try:
        data = call_claude(api_key, text or None, image_b64, media_type)
        return jsonify({"success": True, "data": data})
    except anthropic.AuthenticationError:
        return jsonify({"error": "Invalid API key. Check your Anthropic API key and try again."}), 401
    except anthropic.RateLimitError:
        return jsonify({"error": "Rate limit hit. Please wait a moment and try again."}), 429
    except json.JSONDecodeError as e:
        return jsonify({"error": f"Could not parse AI response as JSON: {e}"}), 500
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/export/csv", methods=["POST"])
def export_csv():
    data = request.json.get("data", {})
    output = io.StringIO()
    writer = csv.writer(output)

    # Header info
    writer.writerow(["Field", "Value"])
    v = data.get("vendor", {})
    writer.writerow(["Vendor Name", v.get("name", "")])
    writer.writerow(["Vendor Address", v.get("address", "")])
    writer.writerow(["Vendor Phone", v.get("phone", "")])
    writer.writerow(["Vendor Email", v.get("email", "")])
    c = data.get("customer", {})
    writer.writerow(["Customer Name", c.get("name", "")])
    writer.writerow(["Customer Address", c.get("address", "")])
    inv = data.get("invoice", {})
    writer.writerow(["Invoice Number", inv.get("number", "")])
    writer.writerow(["Invoice Date", inv.get("date", "")])
    writer.writerow(["Due Date", inv.get("due_date", "")])
    writer.writerow(["Currency", inv.get("currency", "")])
    writer.writerow([])

    # Line items
    writer.writerow(["Description", "Quantity", "Unit", "Unit Price", "Total"])
    for item in data.get("line_items", []):
        writer.writerow([
            item.get("description", ""),
            item.get("quantity", ""),
            item.get("unit", ""),
            item.get("unit_price", ""),
            item.get("total", ""),
        ])
    writer.writerow([])

    t = data.get("totals", {})
    writer.writerow(["Subtotal", t.get("subtotal", "")])
    writer.writerow(["Discount", t.get("discount", "")])
    writer.writerow(["Tax Rate", t.get("tax_rate", "")])
    writer.writerow(["Tax", t.get("tax", "")])
    writer.writerow(["Shipping", t.get("shipping", "")])
    writer.writerow(["Total", t.get("total", "")])

    csv_bytes = output.getvalue().encode("utf-8")
    return Response(
        csv_bytes,
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=invoice_data.csv"},
    )


if __name__ == "__main__":
    app.run(debug=True, port=5000)
