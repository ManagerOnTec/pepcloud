from django.test import TestCase, override_settings


@override_settings(DEBUG=False)
class LoginSessionExpiryMessageTests(TestCase):
    def test_login_shows_message_when_redirected_from_protected_page(self):
        response = self.client.get('/login/', {'next': '/admin/'})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Sua sessão expirou ou você precisa entrar')
