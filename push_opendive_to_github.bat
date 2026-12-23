@echo off
echo Pushing OpenDive v1.3.0 (Skydive Floating Pill Edition) to https://github.com/valyriancipher/OpenDive.git ...
pushd "%~dp0"
if not exist ".git" git init -b main
git add .
git commit -m "Release v1.3.0: Skydive-style floating top-center capsule, animated voice orb, glass annotations & mouse takeover" 2>nul
git remote remove origin 2>nul
git remote add origin https://github.com/valyriancipher/OpenDive.git
git push -u origin main --force
popd
echo.
echo Done! GitHub Actions is now building OpenDive_by_Valyriancipher.exe under Releases (v1.3.0)!
pause
