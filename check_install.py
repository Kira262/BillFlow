import os,subprocess,sys
from backend.vision import engine
import openpyxl,xlrd
if '--cloud' in sys.argv or os.getenv('OPENAI_API_KEY','').strip():
    sys.exit(0)
exe=engine()
if not exe:
    print('Tesseract 5 was not found. Install it with English data or set BILLFLOW_TESSERACT to the full path of tesseract.exe.')
    sys.exit(2)
result=subprocess.run([exe,'--list-langs'],capture_output=True,text=True,errors='replace')
if result.returncode or 'eng' not in (result.stdout+result.stderr).split():
    sys.exit('Install English data (eng.traineddata) for Tesseract.')
print('English OCR available. '+exe)
