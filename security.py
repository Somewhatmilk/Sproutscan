# --- START OF FILE security.py ---
import html
from html.parser import HTMLParser
import os
from cryptography.fernet import Fernet, InvalidToken
from dotenv import load_dotenv

load_dotenv()

ALLOWED_HTML_TAGS = frozenset({'p', 'br', 'strong', 'b', 'em', 'i', 'ul', 'ol', 'li'})
VOID_HTML_TAGS = frozenset({'br'})
SUPPRESSED_HTML_TAGS = frozenset({'script', 'style', 'iframe', 'object', 'embed', 'svg', 'math'})


class _AllowlistHTMLSanitizer(HTMLParser):
    """Strip all HTML attributes and non-allowlisted tags while escaping text."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._out = []
        self._open_tags = []
        self._suppress_depth = 0

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t in SUPPRESSED_HTML_TAGS:
            self._suppress_depth += 1
            return
        if self._suppress_depth > 0:
            return
        if t in ALLOWED_HTML_TAGS:
            self._out.append(f'<{t}>')
            if t not in VOID_HTML_TAGS:
                self._open_tags.append(t)

    def handle_startendtag(self, tag, attrs):
        t = tag.lower()
        if self._suppress_depth > 0:
            return
        if t in VOID_HTML_TAGS:
            self._out.append(f'<{t}>')

    def handle_endtag(self, tag):
        t = tag.lower()
        if t in SUPPRESSED_HTML_TAGS:
            if self._suppress_depth > 0:
                self._suppress_depth -= 1
            return
        if self._suppress_depth > 0:
            return
        if t in ALLOWED_HTML_TAGS and t not in VOID_HTML_TAGS and t in self._open_tags:
            while self._open_tags:
                top = self._open_tags.pop()
                self._out.append(f'</{top}>')
                if top == t:
                    break

    def handle_data(self, data):
        if self._suppress_depth > 0:
            return
        self._out.append(html.escape(data, quote=True))

    def get_html(self):
        while self._open_tags:
            self._out.append(f'</{self._open_tags.pop()}>')
        return ''.join(self._out)


def sanitize_html(raw_html):
    """Return allowlist-sanitized HTML safe to render in rich-text fields."""
    if not raw_html:
        return ''
    parser = _AllowlistHTMLSanitizer()
    parser.feed(str(raw_html))
    parser.close()
    return parser.get_html()


class SecurityManager:
    def __init__(self, key_file='secret.key'):
        self.key_file = key_file
        self.key = self.load_key()
        self.cipher = Fernet(self.key)

    def load_key(self):
        env_key = os.environ.get('FERNET_KEY', '').strip()
        if env_key:
            return env_key.encode()

        if os.path.exists(self.key_file):
            with open(self.key_file, 'rb') as key_file:
                return key_file.read().strip()

        is_prod = (
            os.environ.get('FLASK_ENV', '').lower() == 'production'
            or os.environ.get('ENV', '').lower() == 'production'
        )
        if is_prod:
            raise RuntimeError(
                "FERNET_KEY is not set in production. Generate one with "
                "`python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\"`."
            )

        key = Fernet.generate_key()
        with open(self.key_file, 'wb') as key_file:
            key_file.write(key)
        return key

    def encrypt_data(self, data):
        """Encrypts a string and returns UTF-8 ciphertext string."""
        if not data:
            return None
        return self.cipher.encrypt(data.encode()).decode()

    def decrypt_data(self, encrypted_data):
        """Decrypts ciphertext back to string."""
        if not encrypted_data:
            return ""
        try:
            return self.cipher.decrypt(encrypted_data.encode()).decode()
        except Exception:
            return "[Encrypted Data Error]"

    def decrypt_or_plaintext(self, value):
        """Decrypt Fernet ciphertext, falling back to plaintext for legacy unencrypted rows."""
        if not value:
            return ""
        try:
            return self.cipher.decrypt(value.encode()).decode()
        except (InvalidToken, ValueError, TypeError):
            return value


# Initialize the manager
sec = SecurityManager()
