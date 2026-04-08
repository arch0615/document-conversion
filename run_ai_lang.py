"""Run AI extraction for language + remaining missing metadata."""

import json, os, subprocess, fitz, anthropic

API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
client = anthropic.Anthropic(api_key=API_KEY)

with open('output/_state.json') as f:
    state = json.load(f)

docs = state['documents']
final_dir = 'output/final_pdfs'

need_ai = [d for d in docs if not d.get('language') or d.get('sender', 'not available') == 'not available']
print(f'Docs needing AI pass: {len(need_ai)}')

updated = 0
for i, d in enumerate(need_ai):
    pnum = d['p_number']

    pdf_path = None
    for fn in os.listdir(final_dir):
        if fn.startswith(pnum + '_'):
            pdf_path = os.path.join(final_dir, fn)
            break
    if not pdf_path:
        continue

    # Get text
    doc = fitz.open(pdf_path)
    text = doc[0].get_text().strip()
    doc.close()

    # OCR fallback
    if len(text) < 20:
        try:
            doc = fitz.open(pdf_path)
            pix = doc[0].get_pixmap(dpi=150)
            import tempfile
            with tempfile.NamedTemporaryFile(suffix='.png', delete=False) as tmp:
                tmp.write(pix.tobytes('png'))
                tmp_path = tmp.name
            doc.close()
            result = subprocess.run(
                ['tesseract', tmp_path, 'stdout', '-l', 'eng+fra+deu', '--psm', '6'],
                capture_output=True, text=True, timeout=20
            )
            text = result.stdout.strip()
            os.remove(tmp_path)
        except:
            pass

    if len(text) < 10:
        continue

    # Build field list
    fields = []
    if not d.get('language'):
        fields.append('"language": "FR or EN or DE"')
    if d.get('sender', 'not available') == 'not available':
        fields.append('"sender": "who sent this"')
    if d.get('recipient', 'not available') == 'not available':
        fields.append('"recipient": "who received this"')

    fields_str = ", ".join(fields)
    text_snippet = text[:1500]

    prompt = (
        f"Document: {d['filename']}\n"
        f"Text:\n{text_snippet}\n\n"
        f"Extract as JSON: {{{fields_str}}}. "
        f"Language must be FR, EN, or DE. If unknown write \"not available\"."
    )

    try:
        r = client.messages.create(
            model='claude-haiku-4-5-20251001',
            max_tokens=200,
            messages=[{'role': 'user', 'content': prompt}]
        )
        rt = r.content[0].text.strip()
        if '{' in rt:
            data = json.loads(rt[rt.index('{'):rt.rindex('}') + 1])
            changed = False
            for key in ['language', 'sender', 'recipient']:
                val = data.get(key, 'not available')
                if val and val != 'not available':
                    if key == 'language':
                        d['language'] = val.upper()[:2]
                    elif d.get(key, 'not available') == 'not available':
                        d[key] = val
                    changed = True
            if changed:
                updated += 1
    except Exception as e:
        if 'rate' in str(e).lower():
            import time
            time.sleep(10)

    if (i + 1) % 50 == 0:
        print(f'  {i+1}/{len(need_ai)} processed, {updated} updated...')

with open('output/_state.json', 'w') as f:
    json.dump(state, f)

has_lang = sum(1 for d in docs if d.get('language'))
no_sender = sum(1 for d in docs if d.get('sender', 'not available') == 'not available')
no_recip = sum(1 for d in docs if d.get('recipient', 'not available') == 'not available')
print(f'\nUpdated: {updated}')
print(f'With language: {has_lang}/{len(docs)} ({has_lang*100//len(docs)}%)')
print(f'Missing sender: {no_sender}/{len(docs)}')
print(f'Missing recipient: {no_recip}/{len(docs)}')
