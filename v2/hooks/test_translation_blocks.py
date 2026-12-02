import importlib.util
import unittest
import tempfile,json,sys
from unittest.mock import patch
from pathlib import Path
spec=importlib.util.spec_from_file_location('translate_posts',Path(__file__).resolve().parents[1]/'translate_posts.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
class ParagraphTests(unittest.TestCase):
    def test_html_boundaries_and_nested_list(self):
        post={'fullText':'stale collapsed text','fullHtml':'<h1>Title</h1><p>First <b>paragraph.</b></p><ul><li><p>Nested paragraph.</p></li></ul><table><tr><td>Cell</td></tr></table>'}
        self.assertEqual(module.split_paragraphs(module.get_post_text(post)),['Title','First paragraph.','Nested paragraph.','Cell'])
    def test_mixed_language_does_not_skip_foreign_paragraph(self):
        ps=module.split_paragraphs(module.get_post_text({'fullHtml':'<p>한국어 설명입니다.</p><p>The original English paragraph.</p>'}))
        self.assertEqual([p for p in ps if module.is_english_only(p)],['The original English paragraph.'])
    def test_no_script_text(self):
        self.assertEqual(module.get_post_text({'fullHtml':'<p>Actual text<script>BAD()</script></p>'}),'Actual text')
    def test_nonprose_does_not_trigger_translation(self):
        for value in ['https://naver.me/F1atsZoX','─────────────────','$ANET\n$CSCO\n$HPE','952M22','-']:
            self.assertFalse(module.is_english_only(value),value)
        self.assertTrue(module.is_english_only('$HPE\nTrend Continuation'))
        self.assertTrue(module.is_english_only('东芝扩产HDD'))
    def test_gemini_failure_raises_provider_error_without_codex(self):
        # Codex 폴백 제거 (2026-12-03): Gemini 실패 시 Codex subprocess를
        # 호출하지 않고 TranslationProviderError를 올린다. 'codex' 지정은
        # ValueError (Codex 멤버십 종료 2026-11-17).
        self.assertFalse(hasattr(module, '_run_codex_translation'))
        def no_subprocess(*args, **kw):
            raise AssertionError('subprocess must not be called (no Codex fallback)')
        with patch.dict(module.os.environ, {'ARCHIVE_TRANSLATOR': 'auto'}), \
                patch.object(module, '_run_gemini_translation', side_effect=module.TranslationProviderError('Gemini quota throttled (429, 60s cooldown)')), \
                patch.object(module.subprocess, 'run', side_effect=no_subprocess):
            with self.assertRaises(module.TranslationProviderError):
                module.run_translation_provider('[1] Hello.')
        with patch.dict(module.os.environ, {'ARCHIVE_TRANSLATOR': 'codex'}):
            with self.assertRaises(ValueError):
                module.run_translation_provider('[1] Hello.')
    def test_provider_failure_enqueues_kim_queue(self):
        # provider 실패 시 답글 실패분이 김실장 큐에 인계되고 캐시는 failed로 남는다.
        with tempfile.TemporaryDirectory(prefix='translation-test-', dir=module.V2_ROOT) as tmp:
            root = Path(tmp)
            queue_path = root / '.translation-kim-queue.json'
            cache_path = root / 'translations.json'
            recovery_path = root / '.translations-recovery.json'
            posts = [{'tweetId': 'p1', 'fullText': 'Hello world.',
                      'replies': [{'tweetId': 'r1', 'fullText': 'This is a reply in English.'}]}]
            cache, touched = {}, set()
            with patch.object(module, 'KIM_QUEUE_FILE', queue_path), \
                    patch.object(module, 'CACHE_FILE', cache_path), \
                    patch.object(module, 'RECOVERY_FILE', recovery_path), \
                    patch.object(module, '_run_gemini_translation', side_effect=module.TranslationProviderError('Gemini quota throttled (429, 60s cooldown)')), \
                    patch.object(module.time, 'sleep'):
                success, failed, remaining = module.translate_replies(cache, touched, posts=posts)
            self.assertEqual((success, failed), (0, 1))
            self.assertEqual(cache['reply:p1:r1']['status'], 'failed')
            queued = json.loads(queue_path.read_text(encoding='utf-8'))
            self.assertEqual(len(queued), 1)
            self.assertEqual(queued[0]['key'], 'reply:p1:r1')
            self.assertEqual(queued[0]['kind'], 'reply')
            self.assertEqual(queued[0]['parent_id'], 'p1')
    def test_kim_queue_dedupes_same_key_and_hash(self):
        with tempfile.TemporaryDirectory(prefix='translation-test-', dir=module.V2_ROOT) as tmp:
            queue_path = Path(tmp) / '.translation-kim-queue.json'
            entry = {'key': 'reply:p1:r1', 'kind': 'reply', 'parent_id': 'p1',
                     'reply_id': 'r1', 'text': 'Hello.', 'content_hash': 'abc',
                     'chunk': None, 'error': '429', 'failed_at': '2026-12-03T00:00:00+00:00'}
            with patch.object(module, 'KIM_QUEUE_FILE', queue_path):
                self.assertEqual(module.enqueue_kim_translation(entry), 1)
                self.assertEqual(module.enqueue_kim_translation(entry), 1)
                self.assertTrue(module.dequeue_kim_translation('reply:p1:r1'))
                self.assertFalse(module.dequeue_kim_translation('reply:p1:r1'))
    def test_body_provider_failure_enqueues_kim_queue(self):
        # 본문 경로도 provider 실패 시 김실장 큐에 인계된다 (main 루프).
        with tempfile.TemporaryDirectory(prefix='translation-test-', dir=module.V2_ROOT) as tmp:
            root = Path(tmp)
            queue_path = root / '.translation-kim-queue.json'
            cache = root / 'translations.json'
            (root / 'posts.json').write_text(json.dumps({'posts': [{'id': 'qb', 'fullText': 'New English text.'}]}), encoding='utf-8')
            with patch.object(module, 'KIM_QUEUE_FILE', queue_path), \
                    patch.object(module, 'DATA_DIR', root), \
                    patch.object(module, 'CACHE_FILE', cache), \
                    patch.object(module, 'RECOVERY_FILE', root / '.translations-recovery.json'), \
                    patch.object(module, 'TARGET_CHUNKS', ['posts.json']), \
                    patch.object(module, 'translate_paragraphs', side_effect=module.TranslationProviderError('Gemini quota throttled (429, 60s cooldown)')), \
                    patch.object(module.time, 'sleep'), \
                    patch.object(sys, 'argv', ['translate_posts.py', '--no-replies']):
                self.assertEqual(module.main(), 1)
            queued = json.loads(queue_path.read_text(encoding='utf-8'))
            self.assertEqual(len(queued), 1)
            self.assertEqual(queued[0]['key'], 'qb')
            self.assertEqual(queued[0]['kind'], 'body')
            saved = json.loads(cache.read_text(encoding='utf-8'))['qb']
            self.assertEqual(saved['status'], 'failed')
    def test_failed_refresh_keeps_previous_success(self):
        with tempfile.TemporaryDirectory(prefix='translation-test-',dir=module.V2_ROOT) as tmp:
            root=Path(tmp);cache=root/'translations.json'
            self.assertTrue(root.resolve().is_relative_to(module.V2_ROOT.resolve()))
            prior={'paragraphs':['Old text.'],'translated':['이전 번역.'],'content_hash':'old','status':'ok'}
            cache.write_text(json.dumps({'qa':prior}),encoding='utf-8')
            (root/'posts.json').write_text(json.dumps({'posts':[{'id':'qa','fullText':'New English text.'}]}),encoding='utf-8')
            with patch.object(module,'DATA_DIR',root),patch.object(module,'CACHE_FILE',cache),patch.object(module,'TARGET_CHUNKS',['posts.json']),patch.object(module,'translate_paragraphs',side_effect=RuntimeError('temporary outage')),patch.object(module.time,'sleep'),patch.object(sys,'argv',['translate_posts.py']):
                self.assertEqual(module.main(),1)
            saved=json.loads(cache.read_text(encoding='utf-8'))['qa']
            self.assertEqual(saved['translated'],prior['translated'])
            self.assertEqual(saved['last_attempt']['status'],'failed')
if __name__=='__main__':unittest.main()
