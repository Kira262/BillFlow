import os
import sys
from backend import cloud
from backend.service import serve

if __name__=='__main__':
    cloud.use_session_key(os.environ.pop('OPENAI_API_KEY',''))
    serve('--no-browser' not in sys.argv)
