@echo off
chcp 65001 >nul
setlocal
rem Windows build: venv -> packages -> ffmpeg -> speech model -> speaker models -> exe
rem Run from anywhere; the script moves to its own folder.
cd /d "%~dp0"
set "APP=프리뷰노트가편집기"

echo [1/6] 가상환경 만들기
if not exist .venv\Scripts\python.exe (
    py -3.12 -m venv .venv
    if errorlevel 1 (
        echo py -3.12 을 쓸 수 없어 python 으로 다시 시도합니다.
        python -m venv .venv
        if errorlevel 1 goto :fail_python
    )
)
set "PY=%CD%\.venv\Scripts\python.exe"

echo [2/6] 패키지 설치 (처음에는 오래 걸릴 수 있습니다)
"%PY%" -m pip install --upgrade pip
if errorlevel 1 goto :fail_pip
"%PY%" -m pip install -r requirements.txt pyinstaller nvidia-cublas-cu12 "nvidia-cudnn-cu12==9.*"
if errorlevel 1 goto :fail_pip

echo [3/6] ffmpeg 준비
if exist ffmpeg\ffmpeg.exe if exist ffmpeg\ffprobe.exe (
    echo ffmpeg 폴더가 이미 있어 다운로드를 건너뜁니다.
    goto :ffmpeg_done
)
if exist _ffmpeg_dl rmdir /s /q _ffmpeg_dl
mkdir _ffmpeg_dl
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; Invoke-WebRequest -Uri 'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip' -OutFile '_ffmpeg_dl\ffmpeg.zip'"
if errorlevel 1 goto :fail_ffmpeg
rem gyan.dev publishes <zip>.sha256: exit 0 = match, 1 = mismatch, 2 = checksum not available
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; try { $c = (Invoke-WebRequest -UseBasicParsing -Uri 'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip.sha256').Content } catch { exit 2 }; if ($c -is [byte[]]) { $c = [Text.Encoding]::ASCII.GetString($c) }; $want = ([string]$c).Trim().Split()[0]; if ($want -notmatch '^[0-9A-Fa-f]{64}$') { exit 2 }; $got = (Get-FileHash -Algorithm SHA256 -Path '_ffmpeg_dl\ffmpeg.zip').Hash; if ($got -ieq $want) { exit 0 } else { exit 1 }"
set "SUMCHECK=%errorlevel%"
if "%SUMCHECK%"=="1" goto :fail_checksum
if "%SUMCHECK%"=="0" (
    echo ffmpeg 체크섬^(SHA-256^) 확인 완료.
) else (
    echo 경고: ffmpeg 체크섬 파일을 받지 못해 무결성 확인을 건너뜁니다.
)
powershell -NoProfile -ExecutionPolicy Bypass -Command "Expand-Archive -Path '_ffmpeg_dl\ffmpeg.zip' -DestinationPath '_ffmpeg_dl\x' -Force"
if errorlevel 1 goto :fail_ffmpeg
if not exist ffmpeg mkdir ffmpeg
for /d %%D in (_ffmpeg_dl\x\*) do (
    copy /y "%%D\bin\ffmpeg.exe" ffmpeg\ >nul
    copy /y "%%D\bin\ffprobe.exe" ffmpeg\ >nul
)
if not exist ffmpeg\ffmpeg.exe goto :fail_ffmpeg
if not exist ffmpeg\ffprobe.exe goto :fail_ffmpeg
rmdir /s /q _ffmpeg_dl
:ffmpeg_done

echo [4/6] 음성 인식 모델 준비 (large-v3, 다국어)
rem kept in models\ (PyInstaller --noconfirm empties dist\%APP% on every build)
set "MODEL_CACHE=models\large-v3"
rem .complete is written only after a successful download: an interrupted one is resumed
if exist "%MODEL_CACHE%\.complete" (
    echo 음성 인식 모델이 이미 있어 다운로드를 건너뜁니다.
    goto :model_done
)
echo 처음 한 번 약 3 GB 를 내려받습니다. 인터넷 속도에 따라 수십 분 걸릴 수 있습니다.
"%PY%" -c "import sys; from faster_whisper.utils import download_model; download_model('large-v3', output_dir=sys.argv[1])" "%MODEL_CACHE%"
if errorlevel 1 goto :fail_model
if not exist "%MODEL_CACHE%\model.bin" goto :fail_model
if not exist "%MODEL_CACHE%\config.json" goto :fail_model
if exist "%MODEL_CACHE%\.cache" rmdir /s /q "%MODEL_CACHE%\.cache"
echo ok> "%MODEL_CACHE%\.complete"
:model_done

echo [5/6] 화자 구분 모델 준비 (약 45 MB)
set "DIAR=models\diarization"
if exist "%DIAR%\segmentation.onnx" if exist "%DIAR%\embedding.onnx" (
    echo 화자 구분 모델이 이미 있어 다운로드를 건너뜁니다.
    goto :diar_done
)
if not exist "%DIAR%" mkdir "%DIAR%"
if exist _diar_dl rmdir /s /q _diar_dl
mkdir _diar_dl
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; Invoke-WebRequest -Uri 'https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2' -OutFile '_diar_dl\seg.tar.bz2'"
if errorlevel 1 goto :fail_diar
tar -xjf _diar_dl\seg.tar.bz2 -C _diar_dl
if errorlevel 1 goto :fail_diar
copy /y _diar_dl\sherpa-onnx-pyannote-segmentation-3-0\model.onnx "%DIAR%\segmentation.onnx" >nul
if errorlevel 1 goto :fail_diar
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; Invoke-WebRequest -Uri 'https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/3dspeaker_speech_eres2net_base_sv_zh-cn_3dspeaker_16k.onnx' -OutFile '%DIAR%\embedding.onnx'"
if errorlevel 1 goto :fail_diar
rmdir /s /q _diar_dl
:diar_done

echo [6/6] 프로그램 만들기 (PyInstaller)
rem nvidia.cublas / nvidia.cudnn: the CUDA DLLs (nvidia\*\bin) that ctranslate2 loads on the GPU
"%PY%" -m PyInstaller --noconfirm --onedir --windowed --name %APP% --add-data "ffmpeg;ffmpeg" --collect-all faster_whisper --collect-all ctranslate2 --collect-all sherpa_onnx --collect-all anthropic --collect-binaries nvidia.cublas --collect-binaries nvidia.cudnn launcher.py
if errorlevel 1 goto :fail_pyinstaller
echo 모델을 프로그램 폴더^(models^)에 복사합니다.
xcopy /e /i /y /q models "dist\%APP%\models\" >nul
if errorlevel 1 goto :fail_model_copy
if not exist "dist\%APP%\models\large-v3\model.bin" goto :fail_model_copy
if not exist "dist\%APP%\models\diarization\embedding.onnx" goto :fail_model_copy
copy /y docs\사용설명서.md "dist\%APP%\사용설명서.txt" >nul

echo.
echo 완료.
echo   프로그램: dist\%APP%\%APP%.exe
echo   (dist\%APP% 폴더를 통째로 원하는 곳에 옮겨 쓰세요. models 폴더가 함께 있어야 합니다)
endlocal
pause
exit /b 0

:fail_python
echo 오류: Python 3.11 이상이 필요합니다. https://www.python.org 에서 설치한 뒤 다시 실행하세요.
goto :fail
:fail_pip
echo 오류: 패키지 설치에 실패했습니다. 인터넷 연결을 확인하세요.
goto :fail
:fail_ffmpeg
echo 오류: ffmpeg 를 내려받지 못했습니다. ffmpeg.exe 와 ffprobe.exe 를 ffmpeg 폴더에 직접 넣고 다시 실행하세요.
goto :fail
:fail_checksum
echo 오류: 내려받은 ffmpeg 의 체크섬^(SHA-256^)이 공개된 값과 다릅니다. 다시 실행하거나 ffmpeg.exe 와 ffprobe.exe 를 ffmpeg 폴더에 직접 넣으세요.
if exist _ffmpeg_dl rmdir /s /q _ffmpeg_dl
goto :fail
:fail_model
echo 오류: 음성 인식 모델^(large-v3, 약 3 GB^)을 내려받지 못했습니다. 인터넷 연결과 디스크 여유 공간을 확인하고 다시 실행하세요. 이미 받은 부분은 이어서 받습니다.
goto :fail
:fail_diar
echo 오류: 화자 구분 모델을 내려받지 못했습니다. 인터넷 연결을 확인하고 다시 실행하세요.
goto :fail
:fail_pyinstaller
echo 오류: PyInstaller 빌드에 실패했습니다. 위의 메시지를 확인하세요.
goto :fail
:fail_model_copy
echo 오류: 모델을 dist\%APP%\models 폴더로 복사하지 못했습니다. 디스크 여유 공간을 확인하고 다시 실행하세요.
goto :fail
:fail
endlocal
pause
exit /b 1
