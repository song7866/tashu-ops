# 친구에게 임시 공유

1. `start.command`로 로컬 관제 서버를 켭니다.
2. `share.command`를 더블 클릭합니다. 인수 없이 실행하면 이메일 인증 없는 공개 링크를 만듭니다. 터미널에서는 다음과 같이 실행할 수 있습니다.

   ```sh
   ./share.command
   ```

3. 표시된 HTTPS 주소를 친구에게 전달합니다. 이메일 인증 없이 링크를 가진 누구나 접속할 수 있습니다.

Mac과 두 실행 창을 켜둬야 합니다. 공유 창에서 `Ctrl+C`를 누르면 임시 주소만 종료되고 로컬 관제 서버는 유지됩니다. 다시 실행하면 주소가 바뀝니다. 작업 기록은 각 브라우저에 따로 저장됩니다.

이전 실행 창에서 이메일 입력을 기다리고 있다면 `Ctrl+C`로 취소한 뒤 `share.command`를 다시 더블 클릭하세요. 이메일을 입력할 필요가 없습니다.

API 키·모델·원천 데이터 파일을 공개하지 않습니다. 기존 서버의 localhost·정적 파일 제한은 유지합니다.

이메일 인증이 필요하면 허용할 주소를 `--email`로 명시합니다. 주소 여러 개는 쉼표로 구분하거나 `--email`을 반복합니다.

```sh
./share.command --email 'me@example.com,friend@example.com'
```

이메일 인증 모드는 주소가 없거나 도구가 이메일 제한을 지원하지 않으면 공유를 열지 않습니다. 이메일 주소는 프로젝트 파일에 저장하지 않습니다. `--public`과 `--email`은 함께 사용할 수 없습니다. 공개 모드를 명시하려면 `./share.command --public`을 사용합니다.

공유 도구는 프로젝트의 `.tools/cloudflared` 또는 설치된 `cloudflared`를 사용합니다. 이메일 인증 모드는 이메일 보호를 지원하는 버전이 필요합니다.

공유를 열지 않고 도구와 로컬 서버의 준비 상태만 확인하려면 다음처럼 실행합니다. 이메일은 아직 입력하지 않아도 됩니다.

```sh
./share.command --public --check
```

설정 파일 없이 Quick Tunnel을 사용하며 원본 요청의 Host를 `localhost:8766`으로 맞춥니다. 이메일 인증 모드에서 공개 모드로 자동 전환하지 않습니다.

공식 안내: https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/
