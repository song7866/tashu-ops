import json
import unittest
from unittest.mock import patch

from backend.api_client import APIError
from backend.operation_documents import GUIDE_PATH, operation_guide_html
from backend.ops_assistant import _summary_facts, answer_assistant


class OperationDocumentTests(unittest.TestCase):
    def test_policy_answer_uses_retrieved_documents_and_clickable_sources(self):
        with patch('backend.ops_assistant.stations', side_effect=APIError('no live test data')), \
             patch('backend.ops_assistant.model_name', return_value=''):
            result = answer_assistant({
                'mode': 'chat', 'question': '기본 보충량 계산 기준과 수거 후 최소 유지량 기준을 알려줘.'
            })
        documents = result['data']['operationDocuments']
        ids = {doc['id'] for doc in documents}
        self.assertIn('ops_replenishment', ids)
        self.assertIn('ops_retention', ids)
        self.assertIn('operation_policy', result['tools'])
        self.assertIn('관련 운영 근거', result['answer'])
        self.assertEqual({item['url'] for item in result['sources']},
                         {f'{GUIDE_PATH}#{doc_id}' for doc_id in ids})
        self.assertTrue(all(f'id="{doc_id}"' in operation_guide_html() for doc_id in ids))
        self.assertIn('검색된 운영 근거', json.loads(_summary_facts(result['data'])))

    def test_event_only_question_keeps_event_lookup(self):
        with patch('backend.ops_assistant.model_name', return_value=''):
            result = answer_assistant({'mode': 'chat', 'question': '2026년 12월 DDF는 어디서 열려?'})
        self.assertEqual(result['tools'], ['event_search'])
        self.assertNotIn('operationDocuments', result['data'])
        self.assertIn('캠퍼스혁신파크', result['answer'])

    def test_unavailable_corpus_preserves_builtin_policy(self):
        with patch('backend.operation_documents.search_operations', side_effect=FileNotFoundError), \
             patch('backend.ops_assistant.model_name', return_value=''):
            result = answer_assistant({'mode': 'chat', 'question': '수거 후 유지 재고의 기준 알려줘'})
        self.assertIn('operation_policy', result['tools'])
        self.assertIn('유지 재고', result['answer'])
        self.assertNotIn('operationDocuments', result['data'])


if __name__ == '__main__':
    unittest.main()
