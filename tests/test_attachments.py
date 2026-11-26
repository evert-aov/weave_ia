import base64
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from pydantic import ValidationError
from app.models import ChatRequest, ChatMessage
from app.config import Settings
from app.providers.vertex import VertexProvider
from app.edits import normalize_target_format, format_instruction

class AttachmentTests(unittest.IsolatedAsyncioTestCase):
    def test_documents_are_independent_of_active_context_and_are_validated(self):
        pdf=base64.b64encode(b'%PDF-1.7 example').decode()
        request=ChatRequest(message='Analiza',includeDocumentContext=False,attachments=[{'name':'a.pdf','mimeType':'application/pdf','data':pdf}])
        self.assertEqual(len(request.attachments),1)
        for item in [{'name':'bad.pdf','mimeType':'application/pdf','data':'AAAA'}, {'name':'a','mimeType':'text/plain','text':'ok','data':'AAAA'}]:
            with self.assertRaises(ValidationError): ChatRequest(message='Analiza',attachments=[item])
        value='{"operations":[{"type":"setCells","sheetId":"a","cells":{"A1":{"raw":"**literal**"}}}]}'
        self.assertEqual(normalize_target_format('workbook:control',value,'sheet'),value)

    async def test_provider_receives_pdf_as_inline_data_and_text_as_separate_part(self):
        provider=VertexProvider(Settings(_env_file=None,ai_service_token='test',gemini_api_key='test',gcp_project_id='test'))
        pdf=base64.b64encode(b'%PDF-1.7 example').decode()
        request=ChatRequest(message='Analiza',attachments=[{'name':'a.pdf','mimeType':'application/pdf','data':pdf},{'name':'b.txt','mimeType':'text/plain','text':'contenido adjunto'}])
        response=MagicMock();response.status_code=200;response.json.return_value={'candidates':[{'content':{'parts':[{'text':'Respuesta'}]}}]}
        try:
            with patch.object(provider.client,'post',new_callable=AsyncMock,return_value=response) as post:
                await provider.generate('Instrucción',[ChatMessage(role='user',content='Analiza')],attachments=request.attachments)
                parts=post.call_args.kwargs['json']['contents'][-1]['parts']
                self.assertEqual(parts[1]['inlineData']['data'],pdf)
                self.assertIn('contenido adjunto',parts[2]['text'])
        finally: await provider.close()


    async def test_images_are_validated_and_forwarded_as_visual_parts(self):
        samples = {'image/png': b'\x89PNG\r\n\x1a\nexample', 'image/jpeg': b'\xff\xd8\xffexample', 'image/gif': b'GIF89aexample', 'image/webp': b'RIFF0000WEBPexample'}
        for mime, value in samples.items():
            data = base64.b64encode(value).decode()
            request = ChatRequest(message='Describe', includeDocumentContext=False, attachments=[{'name': 'image', 'mimeType': mime, 'data': data}])
            provider = VertexProvider(Settings(_env_file=None, ai_service_token='test', gemini_api_key='test', gcp_project_id='test'))
            response = MagicMock(); response.status_code = 200; response.json.return_value = {'candidates': [{'content': {'parts': [{'text': 'Image description'}]}}]}
            try:
                with patch.object(provider.client, 'post', new_callable=AsyncMock, return_value=response) as post:
                    await provider.generate('Instruction', [ChatMessage(role='user', content='Describe')], attachments=request.attachments)
                    part = post.call_args.kwargs['json']['contents'][-1]['parts'][1]
                    self.assertEqual(part, {'inlineData': {'mimeType': mime, 'data': data}})
            finally:
                await provider.close()
        for mime in samples:
            with self.assertRaises(ValidationError):
                ChatRequest(message='Describe', attachments=[{'name': 'image', 'mimeType': mime, 'data': base64.b64encode(b'not an image').decode()}])
        with self.assertRaises(ValidationError):
            ChatRequest(message='Describe', attachments=[{'name': 'image.svg', 'mimeType': 'image/svg+xml', 'data': 'AAAA'}])

    async def test_audios_are_validated_and_forwarded_as_audio_parts(self):
        samples = [
            ('audio/wav', b'RIFF\x24\x00\x00\x00WAVEfmt '),
            ('audio/mp3', b'ID3\x04\x00example'),
            ('audio/mp3', b'\xff\xfb\x90\x00example'),
            ('audio/mpeg', b'ID3\x04\x00example'),
            ('audio/ogg', b'OggS\x00\x02example'),
            ('audio/aac', b'\xff\xf1\x60\x40example'),
            ('audio/flac', b'fLaC\x00\x00\x00\x22example'),
            ('audio/webm', b'\x1a\x45\xdf\xa3\x9fexample'),
            ('audio/mp4', b'\x00\x00\x00\x1cftypM4A '),
        ]
        for mime, value in samples:
            data = base64.b64encode(value).decode()
            request = ChatRequest(
                message='Transcribe este audio',
                includeDocumentContext=False,
                attachments=[{'name': 'nota-voz', 'mimeType': mime, 'data': data}],
            )
            provider = VertexProvider(Settings(_env_file=None, ai_service_token='test', gemini_api_key='test', gcp_project_id='test'))
            response = MagicMock()
            response.status_code = 200
            response.json.return_value = {'candidates': [{'content': {'parts': [{'text': 'Transcripción'}]}}]}
            try:
                with patch.object(provider.client, 'post', new_callable=AsyncMock, return_value=response) as post:
                    await provider.generate('Instruction', [ChatMessage(role='user', content='Transcribe')], attachments=request.attachments)
                    part = post.call_args.kwargs['json']['contents'][-1]['parts'][1]
                    self.assertEqual(part, {'inlineData': {'mimeType': mime, 'data': data}})
            finally:
                await provider.close()
        for mime in ('audio/wav', 'audio/mp3', 'audio/mpeg', 'audio/ogg', 'audio/aac', 'audio/flac', 'audio/webm', 'audio/mp4'):
            with self.subTest(invalid_mime=mime), self.assertRaises(ValidationError):
                ChatRequest(message='Transcribe', attachments=[{'name': 'audio', 'mimeType': mime, 'data': base64.b64encode(b'not audio').decode()}])
        with self.assertRaises(ValidationError):
            ChatRequest(message='Transcribe', attachments=[{'name': 'song.mid', 'mimeType': 'audio/midi', 'data': base64.b64encode(b'MThd').decode()}])

class LargeChatContracts(unittest.TestCase):
    def test_large_database_documents_and_prompt(self):
        request = ChatRequest(message='x' * 250_000, attachments=[
            {'name': f'document-{index}', 'mimeType': 'text/plain', 'text': 'a' * 800_000}
            for index in range(3)
        ])
        self.assertEqual(len(request.attachments), 3)
        with self.assertRaises(ValidationError):
            ChatRequest(message='x' * 250_001)
        with self.assertRaises(ValidationError):
            ChatRequest(message='Analiza', attachments=[{'name': 'large', 'mimeType': 'text/plain', 'text': 'x' * 800_001}])
