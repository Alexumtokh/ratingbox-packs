#!/usr/bin/env python3
"""Builds manifest.v2.json for the format 2 packs (`*.ndjson.gz`) in packs/.

Copy of RatingBox `tool/packs_repo/build_manifest_v2.py`; it belongs in the
packs repo as `scripts/build_manifest_v2.py`, next to build_manifest.py (which
keeps writing manifest.json for the old `.json` / `.zip` files only, so older
apps never see a `.ndjson.gz`).

Same folders and rules as build_manifest.py (kind from the folder, version +1
only when sha256 changed, optional packs/titles.json, flat unique names). Each
entry also carries what the first line of the file says, so the app knows it
without a download:
  book_id     the book of the file (`book_id`, old packs: `id`)
  book_title  the title of a book pack (`kind: book`)
  folder      the default folder path of a book pack (`folder`)
  feature     the feature code of a questions pack
  legacy      {id, sha256} of the old file with the same name and the same
              content (packs/x/NAME.json.zip etc.): a device that has it
              imported does not download again
Usage: build_manifest_v2.py <packs dir> <manifest path> [<out dir>]
"""
import gzip
import hashlib
import json
import os
import re
import shutil
import sys
import time
import zipfile

packs_dir, manifest_path = sys.argv[1], sys.argv[2]
out_dir = sys.argv[3] if len(sys.argv) > 3 else None

KINDS = {"": "questions", "questions": "questions", "books": "book",
         "dicts": "dict"}
ROW = "$"


def decode(text):
    docs = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        obj = json.loads(line)
        path = obj.pop(ROW, None)
        if path is None:
            docs.append(obj)
            continue
        target = docs[-1]
        parts = path.split(".")
        for key in parts[:-1]:
            target = target[key][-1]
        target.setdefault(parts[-1], []).append(obj)
    return docs


def old_docs(path):
    """Documents of an old pack (.json, or .zip with .json inside)."""
    with open(path, "rb") as f:
        data = f.read()
    raws = []
    if data[:4] == b"PK\x03\x04":
        with zipfile.ZipFile(path) as z:
            for n in z.namelist():
                b = n.split("/")[-1]
                if b.lower().endswith(".json") and not b.startswith(".") \
                        and not n.startswith("__MACOSX"):
                    raws.append(z.read(n).decode("utf-8"))
    else:
        raws.append(data.decode("utf-8"))
    docs = []
    for r in raws:
        v = json.loads(r)
        docs += [v] if isinstance(v, dict) else v
    return docs


def canon(docs):
    # `folder` only places a new book: the app's data is the same without it
    return json.dumps([{k: v for k, v in d.items() if k != "folder"} for d in docs],
                      ensure_ascii=False, sort_keys=True)


old = {}
if os.path.exists(manifest_path):
    with open(manifest_path, encoding="utf-8") as f:
        old = {e["id"]: e for e in json.load(f).get("files", [])}

titles = {}
titles_path = os.path.join(packs_dir, "titles.json")
if os.path.exists(titles_path):
    with open(titles_path, encoding="utf-8") as f:
        titles = json.load(f)

files, bad, seen = [], [], {}
for folder, kind in KINDS.items():
    folder_path = os.path.join(packs_dir, folder)
    if not os.path.isdir(folder_path):
        continue
    names = sorted(os.listdir(folder_path))
    for name in names:
        path = os.path.join(folder_path, name)
        if not os.path.isfile(path) or not name.endswith(".ndjson.gz"):
            continue
        if not re.fullmatch(r"[A-Za-z0-9._-]+", name):
            bad.append(os.path.join(folder, name))
            continue
        if name in seen:
            sys.exit(f"Bir xil fayl nomi ikki papkada: {seen[name]} va "
                     f"{os.path.join(folder, name)}")
        seen[name] = os.path.join(folder, name)
        with open(path, "rb") as f:
            data = f.read()
        try:
            docs = decode(gzip.decompress(data).decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            sys.exit(f"{name}: o'qib bo'lmadi ({e})")
        if not docs:
            sys.exit(f"{name}: hujjat yo'q")
        head = docs[0]
        file_id = name[: -len(".ndjson.gz")]
        sha = hashlib.sha256(data).hexdigest()
        prev = old.get(file_id, {})
        prev_version = int(prev.get("version", 0))
        version = prev_version if prev.get("sha256") == sha else prev_version + 1
        doc_kind = head.get("kind") or kind
        entry = {"id": file_id, "version": version, "file": name,
                 "sha256": sha, "size": len(data), "kind": doc_kind}
        book_id = head.get("book_id") or (head.get("id") if doc_kind == "questions" else None)
        if book_id:
            entry["book_id"] = book_id
        if doc_kind == "questions" and isinstance(head.get("feature"), int):
            entry["feature"] = head["feature"]
        if doc_kind == "book":
            if head.get("title"):
                entry["book_title"] = head["title"]
            if isinstance(head.get("folder"), list) and head["folder"]:
                entry["folder"] = [str(x) for x in head["folder"] if str(x).strip()]
        title = titles.get(file_id) or head.get("title")
        if title:
            entry["title"] = title
        # the old file with the same content (only when it decodes the same)
        for old_name in (f"{file_id}.json.zip", f"{file_id}.zip", f"{file_id}.json"):
            old_path = os.path.join(folder_path, old_name)
            if not os.path.isfile(old_path):
                continue
            try:
                if canon(old_docs(old_path)) == canon(docs):
                    with open(old_path, "rb") as f:
                        entry["legacy"] = {
                            "id": re.sub(r"\.(json|zip)$", "", old_name),
                            "sha256": hashlib.sha256(f.read()).hexdigest(),
                        }
            except Exception:  # noqa: BLE001
                pass
            break
        files.append(entry)
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
            shutil.copyfile(path, os.path.join(out_dir, name))
        print(f"{doc_kind:9} {file_id}  v{version}"
              f"{'  (new)' if version != prev_version else ''}"
              f"{'  = ' + entry['legacy']['id'] if 'legacy' in entry else ''}")

if bad:
    sys.exit("Fayl nomida faqat lotin harflari, raqam, '.', '-', '_' bo'lsin "
             "(bo'sh joy yo'q): " + ", ".join(bad))

with open(manifest_path, "w", encoding="utf-8") as f:
    json.dump({"generated": int(time.time()), "format": 2, "files": files}, f,
              ensure_ascii=False, indent=2)
    f.write("\n")
print(f"{manifest_path}: {len(files)} files")
