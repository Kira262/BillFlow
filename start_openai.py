"""Windows foreground launcher. Keep the key out of subprocess environments."""
import os
from getpass import getpass
from backend import cloud
from backend.service import serve

if __name__ == '__main__':
    key = os.environ.pop('OPENAI_API_KEY','').strip()
    cloud.use_session_key(key or getpass('OpenAI API key (hidden, Enter to skip): '))
    del key
    serve(prefer_cloud=True)
