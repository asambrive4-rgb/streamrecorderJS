# Patreaction Player & Downloader (Chrome 확장 프로그램)

`Patreaction` (`patreaction.com`) 영상 재생에 필요한 `Referer` 헤더 자동 적용과 `streamrecorderJS` 연동 다운로드 기능을 하나의 Manifest V3 확장으로 제공합니다.

## 주요 기능
1. **Referer 자동 적용 (ModBox 대체)**
   - `patreaction.com`에서 `mux.com`, `vimeo.com`, `vimeocdn.com`, `streamable.com`으로 보내는 요청에 `Referer: https://www.patreon.com/`을 자동 설정합니다.
2. **영상 스트림 자동 감지**
   - 현재 탭에서 재생되는 Mux / Vimeo / Streamable 영상(`.m3u8`, `.mp4`, 임베드 URL)을 백그라운드에서 자동 감지하고 툴바 아이콘 배지에 개수를 표시합니다.
3. **streamrecorderJS 연동 + 오프라인 폴백**
   - 팝업에서 **크리에이터(폴더명)** 와 **영상 제목(파일명)** 을 바로 편집할 수 있습니다.
   - `streamrecorderJS` 서버(`http://127.0.0.1:8765`)가 실행 중이면 원클릭으로 **Patreon 다운로드 대기열**에 등록됩니다.
   - 서버가 꺼져 있으면 MP4는 브라우저 직접 다운로드, HLS(`.m3u8`)/임베드는 `yt-dlp` 명령어(`--referer` 및 파일명 포함) 원클릭 복사로 동작합니다.

## Chrome 설치 방법
1. Chrome 주소창에 `chrome://extensions` 입력 후 이동합니다.
2. 우측 상단 **개발자 모드**가 켜져 있는지 확인합니다.
3. **압축해제된 확장 프로그램을 로드합니다.** 클릭 후 이 폴더(`chrome-extension/patreaction-downloader`)를 선택합니다.
4. 기존 `ModBox`에 설정해 둔 `mux.com` `referer` 규칙은 중복을 피하기 위해 끄거나 `ModBox`를 비활성화해 주세요.
