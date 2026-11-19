Склонируйте приватный репозиторий:

  git clone <URL_РЕПОЗИТОРИЯ> Notepad
  cd Notepad
          
Создайте окружение:

   py -m venv .venv
   & ".\.venv\Scripts\Activate.ps1"
   python -m pip install --upgrade pip
   pip install -r .\fastapi_project\requirements.txt
