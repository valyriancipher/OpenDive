@echo off
echo Pushing OpenDive to https://github.com/valyriancipher/OpenDive.git ...
pushd "%~dp0"
if not exist ".git" git init -b main
git add .
git commit -m "Initial commit: OpenDive cross-platform screen guide & desktop assistant" 2>nul
git remote remove origin 2>nul
git remote add origin https://github.com/valyriancipher/OpenDive.git
git push -u origin main --force
popd
echo.
echo Done! GitHub Actions is now building OpenDive_by_Valyriancipher.exe under Releases!
pause
