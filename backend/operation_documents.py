"""Search the reviewable guidance that explains existing Tashu operating rules."""

from functools import lru_cache
from html import escape
import json

from sklearn.feature_extraction.text import TfidfVectorizer

from .paths import ROOT


CORPUS = ROOT / 'rag' / 'operations' / 'operations_policy_corpus.json'
GUIDE_PATH = '/operation-guide'
TOP_K = 3


@lru_cache(maxsize=1)
def _index():
    payload = json.loads(CORPUS.read_text(encoding='utf-8'))
    documents = tuple(payload['documents'])
    vectorizer = TfidfVectorizer(analyzer='char', ngram_range=(2, 4), norm='l2')
    matrix = vectorizer.fit_transform([doc['text'] for doc in documents])
    return documents, vectorizer, matrix


def search_operations(query):
    documents, vectorizer, matrix = _index()
    scores = (matrix @ vectorizer.transform([query]).T).toarray().ravel()
    ranked = sorted(range(len(documents)), key=lambda i: -scores[i])[:TOP_K]
    results = []
    for i in ranked:
        if scores[i] <= 0:
            break
        doc = documents[i]
        results.append({
            'id': doc['id'], 'title': doc['title'], 'type': doc['document_type'],
            'text': doc['text'].partition('\n')[2].strip(),
            'url': f"{GUIDE_PATH}#{doc['id']}",
        })
    return results


def _reference_html(reference):
    url = reference.get('url')
    if url and url.startswith('https://www.tashu.or.kr/'):
        return f'<li><a href="{escape(url, quote=True)}">{escape(reference["publisher"])}의 원문</a></li>'
    path = reference.get('path')
    if not path:
        return ''
    lines = f'{reference["line_start"]}–{reference["line_end"]}행'
    return (f'<li>{escape(reference["section"])} · '
            f'<code>{escape(path)}</code> · {lines}</li>')


def operation_guide_html():
    documents, _, _ = _index()
    sections = []
    for doc in documents:
        paragraphs = doc['text'].splitlines()[1:]
        body = ''.join(f'<p>{escape(line)}</p>' for line in paragraphs if line.strip())
        refs = ''.join(_reference_html(ref) for ref in doc['references'])
        sections.append(
            f'<section id="{escape(doc["id"], quote=True)}">'
            f'<h2>{escape(doc["title"])}</h2><small>{escape(doc["document_type"])}</small>'
            f'{body}<ul>{refs}</ul></section>'
        )
    return ('<!doctype html><html lang="ko"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>타슈 관제 운영 근거</title>'
            '<style>body{max-width:55rem;margin:2rem auto;padding:0 1rem;line-height:1.65;'
            'font-family:system-ui,sans-serif;color:#161616;background:#fff}'
            'section{border-top:1px solid #ddd;padding:1rem 0}'
            'section:target{background:#f2f5f6}h2{margin-bottom:.1rem}small{color:#4a4a4a}'
            'code{overflow-wrap:anywhere}</style></head><body><main>'
            '<a href="/">타슈 관제로 돌아가기</a><h1>타슈 관제 운영 근거</h1>'
            '<p>팀 관제 구현의 판단 기준과 타슈 공식 공개 안내를 표시합니다.</p>'
            + ''.join(sections) + '</main></body></html>')
