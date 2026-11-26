"""Chats independientes, compatibilidad con historial anterior y protocolo de edición."""
import json
import unittest
from datetime import datetime, timezone
from app.history import ConversationChanged
from app.models import ChatResponse, EditTarget, ChatRequest
from app.edits import edit_instruction, validate_edits
from app.providers.vertex import ProviderUnavailable
from mongo_helpers import make_test_store, AsyncMockDatabase

class ConversationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = AsyncMockDatabase()
        self.store = make_test_store(self.db)
        await self.store.initialize()

    async def test_threads_have_separate_histories_and_leases_and_survive_restart(self):
        a = await self.store.create_conversation('alice', 'Física')
        b = await self.store.create_conversation('alice', 'Matemática')
        sa = await self.store.conversation_scope('alice', a.id)
        sb = await self.store.conversation_scope('alice', b.id)
        ta = await self.store.begin_turn(sa, 'Carga', 20)
        tb = await self.store.begin_turn(sb, 'Derivada', 20)
        self.assertEqual(tb.history, [])
        await self.store.finish_turn(ta, 'Coulomb')
        await self.store.finish_turn(tb, 'Cálculo')
        reopened = make_test_store(self.db)
        self.assertEqual([m.content for m in (await reopened.page(sa)).messages], ['Carga', 'Coulomb'])
        self.assertEqual([m.content for m in (await reopened.page(sb)).messages], ['Derivada', 'Cálculo'])
        with self.assertRaises(ConversationChanged): await reopened.conversation_scope('bob', a.id)

    async def test_deletion_invalidates_pending_response_without_deleting_other_chat(self):
        a = await self.store.create_conversation('alice', 'Borrar')
        b = await self.store.create_conversation('alice', 'Conservar')
        scope = await self.store.conversation_scope('alice', a.id)
        pending = await self.store.begin_turn(scope, 'Pregunta', 20)
        await self.store.delete_conversation('alice', a.id)
        with self.assertRaises(ConversationChanged): await self.store.finish_turn(pending, 'Tarde')
        with self.assertRaises(ConversationChanged): await self.store.conversation_scope('alice', a.id)
        self.assertTrue(await self.store.conversation_scope('alice', b.id))

    async def test_legacy_history_is_kept_and_default_deleted_chat_is_not_recreated(self):
        turn = await self.store.begin_turn('alice', 'Antiguo', 20)
        await self.store.finish_turn(turn, 'Historial')
        await self.store.list_conversations('alice')
        scope = await self.store.conversation_scope('alice')
        self.assertEqual(len((await self.store.page(scope)).messages), 2)
        await self.store.rename_conversation('alice', 'default', 'Mi chat')
        self.assertEqual((await self.store.list_conversations('alice'))[0].title, 'Mi chat')
        await self.store.delete_conversation('alice', 'default')
        self.assertEqual(await self.store.list_conversations('alice'), [])

class EditProtocolTests(unittest.TestCase):
    def response(self, edits, reply='Cambio preparado'):
        return ChatResponse(reply=json.dumps({'reply': reply, 'edits': edits}), model='fake', timestamp=datetime.now(timezone.utc).isoformat())

    def test_validates_exact_replacement_and_rejects_unknown_or_ambiguous_target(self):
        targets = [EditTarget(id='latex:source', text='x+x')]
        result = validate_edits(self.response([{'target': 'latex:source', 'before': 'x+x', 'after': '2x'}]), targets)
        self.assertEqual(result.edits[0].after, '2x')
        for target, before in [('another', 'x+x'), ('latex:source', 'x')]:
            with self.assertRaises(ProviderUnavailable): validate_edits(self.response([{'target': target, 'before': before, 'after': 'y'}]), targets)

    def test_context_opt_out_removes_edit_targets(self):
        request = ChatRequest(message='Hola', includeDocumentContext=False, editTargets=[{'id': 'secret', 'text': 'private'}])
        self.assertEqual(request.editTargets, [])

    def test_rejects_claimed_changes_without_executable_edits(self):
        targets = [EditTarget(id='workbook:control', text='{}')]
        response = self.response([], 'He actualizado el libro cmake2_final y agregué las hojas.')
        with self.assertRaisesRegex(ProviderUnavailable, 'success_claim_without_edits'):
            validate_edits(response, targets, 'sheet')

        # Las respuestas conversacionales legítimas pueden explicar una situación sin afirmar que ya editaron.
        no_change = self.response([], 'Puedo modificar el libro cuando me indiques qué hoja revisar.')
        self.assertEqual(validate_edits(no_change, targets, 'sheet').edits, [])

    def test_detects_document_format_and_strips_raw_markdown_per_target_type(self):
        word_prompt = edit_instruction([EditTarget(id='page:p1:append', text='')], 'doc')
        self.assertIn('Formato Word', word_prompt)
        self.assertNotIn('Formato Hoja de cálculo', word_prompt)

        sheet_prompt = edit_instruction([EditTarget(id='cell:s1:1:1', text='')], 'sheet')
        self.assertIn('Formato Hoja de cálculo Excel', sheet_prompt)
        self.assertIn('setRangeStyle', sheet_prompt)
        self.assertIn('reply no modifica el libro', sheet_prompt)

        targets = [
            EditTarget(id='cell:s1:1:1', text=''),
            EditTarget(id='cell:s1:1:2', text=''),
            EditTarget(id='cell:s1:1:3', text=''),
            EditTarget(id='slide:1:append', text=''),
            EditTarget(id='latex:source', text=''),
            EditTarget(id='code:b1', text=''),
            EditTarget(id='page:p1:append', text=''),
        ]
        validated = validate_edits(self.response([
            {'target': 'cell:s1:1:1', 'before': '', 'after': '**Total Ventas**'},
            {'target': 'cell:s1:1:2', 'before': '', 'after': '`=SUM(B2:B5)`'},
            {'target': 'cell:s1:1:3', 'before': '', 'after': '=C2*D2'},
            {'target': 'slide:1:append', 'before': '', 'after': '## Objetivos\n- **Innovación** *continua*'},
            {'target': 'latex:source', 'before': '', 'after': '```latex\n## Resultados\nTexto **clave**\n```'},
            {'target': 'code:b1', 'before': '', 'after': '```python\nprint(1)\n```'},
            {'target': 'page:p1:append', 'before': '', 'after': '```markdown\n## Resumen\nTexto\n```'},
        ]), targets)
        by_target = {edit.target: edit.after for edit in validated.edits}
        self.assertEqual(by_target['cell:s1:1:1'], 'Total Ventas')
        self.assertEqual(by_target['cell:s1:1:2'], '=SUM(B2:B5)')
        self.assertEqual(by_target['cell:s1:1:3'], '=C2*D2')
        self.assertEqual(by_target['slide:1:append'], 'Objetivos\n• Innovación continua')
        self.assertEqual(by_target['latex:source'], '\\subsection{Resultados}\nTexto \\textbf{clave}')
        self.assertEqual(by_target['code:b1'], 'print(1)')
        self.assertEqual(by_target['page:p1:append'], '## Resumen\nTexto')

class ConversationApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_full_edit_contract_and_chat_ownership_over_http(self):
        import httpx
        from app.main import create_app
        from app.config import Settings
        from app.service import ChatService
        class Provider:
            async def generate(self, instruction, messages, editing=False, *args, **kwargs):
                assert editing
                assert 'DESTINOS DISPONIBLES' in instruction
                return ChatResponse(reply=json.dumps({'reply': 'Cambio preparado', 'edits': [{'target': 'latex:source', 'before': 'x+x', 'after': '2x'}]}), model='fake', timestamp='2026-10-27T00:00:00Z')
        settings = Settings(_env_file=None, ai_service_token='test')
        app = create_app(ChatService(Provider(), settings), settings, history_store=make_test_store())
        headers = {'x-ai-service-token': 'test', 'x-weave-user-id': 'alice'}
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test', headers=headers) as client:
                created = await client.post('/internal/conversations', json={'title': 'Nuevo chat'})
                self.assertEqual(created.status_code, 200)
                cid = created.json()['id']
                response = await client.post('/internal/chat', json={'message': 'Simplifica', 'persistHistory': True, 'conversationId': cid, 'editTargets': [{'id': 'latex:source', 'text': 'x+x'}]})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()['edits'][0]['after'], '2x')
                history = await client.get('/internal/history', params={'conversationId': cid})
                self.assertEqual([m['content'] for m in history.json()['messages']], ['Simplifica', 'Cambio preparado'])
                other = await client.get('/internal/history', params={'conversationId': cid}, headers={'x-weave-user-id': 'bob'})
                self.assertEqual(other.status_code, 409)
                listing = await client.get('/internal/conversations')
                self.assertTrue(any(c['id'] == cid and c['title'] == 'Simplifica' for c in listing.json()))
                self.assertEqual((await client.delete(f'/internal/conversations/{cid}')).status_code, 200)
                self.assertEqual((await client.get('/internal/history', params={'conversationId': cid})).status_code, 409)
