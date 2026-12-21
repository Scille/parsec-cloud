## Info

- Timestamp: 2026-12-21T12:04:27.877Z
- OnlyOffice version: 9.3.0 (build 138)
- Document: document.docx (word)
- Scenario:
  1. Alice opens the document alone and acquires the save lock with `isSaveLock`.
  2. Before sending any `saveChanges`, Alice cancels the pending save with `unSaveLock`.
  3. The document server releases the save lock without establishing a save point or changing the change history, and replies with `unSaveLock` whose fields are all `-1`.

## Events

### 12:04:16.465       Alice           [Transport WebSocket] ws-open

```json
"ws://127.0.0.1:8080/9.3.0-08781ad6fa57d0770721a92f6a949989/web-apps/apps/documenteditor/main/../../../../doc/drivemxx88o0o-word/c/?shardkey=drivemxx88o0o-word&EIO=4&transport=websocket"
```

### 12:04:16.470   <-  Alice           [Transport Engine.IO] open

```json
{
  "eio": "open",
  "payload": {
    "sid": "Vc0lbSjXebNZIq-QAAAC",
    "upgrades": [],
    "pingInterval": 25000,
    "pingTimeout": 20000,
    "maxPayload": 100000000
  }
}
```

### 12:04:16.515   <-  Alice           license

```json
{
  "type": "license",
  "license": {
    "type": 3,
    "light": false,
    "mode": 0,
    "rights": 1,
    "buildVersion": "9.3.0",
    "buildNumber": 138,
    "protectionSupport": true,
    "isAnonymousSupport": true,
    "liveViewerSupport": true,
    "branding": false,
    "customization": false,
    "advancedApi": false
  }
}
```

### 12:04:16.673   ->  Alice           auth

```json
{
  "type": "auth",
  "docid": "drivemxx88o0o-word",
  "documentCallbackUrl": "http://host.containers.internal:8091/callback",
  "token": "fghhfgsjdgfjs",
  "user": {
    "id": "de10a11cec0010000000000000000000",
    "username": "Alice",
    "firstname": null,
    "lastname": null,
    "indexUser": -1
  },
  "editorType": 0,
  "lastOtherSaveTime": -1,
  "block": [],
  "sessionId": null,
  "sessionTimeConnect": null,
  "sessionTimeIdle": 0,
  "documentFormatSave": 65,
  "isCloseCoAuthoring": false,
  "openCmd": {
    "c": "open",
    "id": "drivemxx88o0o-word",
    "userid": "de10a11cec0010000000000000000000",
    "format": "docx",
    "url": "http://host.containers.internal:8091/document.docx",
    "title": "document.docx",
    "nobase64": true,
    "outputformat": 8193,
    "convertToOrigin": ".pdf.xps.oxps.djvu"
  },
  "lang": "en",
  "mode": "edit",
  "permissions": {
    "edit": true
  },
  "encrypted": false,
  "IsAnonymousUser": false,
  "timezoneOffset": -60,
  "headingsColor": null,
  "coEditingMode": "fast",
  "time": 3500,
  "supportAuthChangesAck": true
}
```

### 12:04:16.696   <-  Alice           auth

```json
{
  "type": "auth",
  "result": 1,
  "sessionId": "KEagbOiBCJPZmcFYAAAD",
  "sessionTimeConnect": 1797854656515,
  "participants": [
    {
      "id": "de10a11cec00100000000000000000001",
      "idOriginal": "de10a11cec0010000000000000000000",
      "username": "Alice",
      "indexUser": 1,
      "view": false,
      "connectionId": "KEagbOiBCJPZmcFYAAAD",
      "isCloseCoAuthoring": false,
      "isLiveViewer": false,
      "encrypted": false
    }
  ],
  "locks": {},
  "indexUser": 1,
  "hasForgotten": false,
  "jwt": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJkb2N1bWVudCI6eyJrZXkiOiJkcml2ZW14eDg4bzBvLXdvcmQiLCJwZXJtaXNzaW9ucyI6eyJlZGl0Ijp0cnVlfSwiZHNfZW5jcnlwdGVkIjpmYWxzZX0sImVkaXRvckNvbmZpZyI6eyJ1c2VyIjp7ImlkIjoiZGUxMGExMWNlYzAwMTAwMDAwMDAwMDAwMDAwMDAwMDAiLCJuYW1lIjoiQWxpY2UiLCJpbmRleCI6MX0sImRzX2lzQ2xvc2VDb0F1dGhvcmluZyI6ZmFsc2UsImRzX3Nlc3Npb25UaW1lQ29ubmVjdCI6MTc5Nzg1NDY1NjUxNX0sImlhdCI6MTc5Nzg1NDY1NiwiZXhwIjoxODAwNDQ2NjU2fQ.kAXGOnHZfkM-Tf76iJsfctnIkscZYIAVjhbNWEjrHJw",
  "g_cAscSpellCheckUrl": "",
  "buildVersion": "9.3.0",
  "buildNumber": 138,
  "licenseType": 3,
  "settings": {
    "spellcheckerUrl": "",
    "reconnection": {
      "attempts": 50,
      "delay": 2000
    },
    "binaryChanges": false,
    "websocketMaxPayloadSize": 4096,
    "maxChangesSize": 157286400,
    "limits_image_size": 26214400,
    "limits_image_types_upload": "jpg;jpeg;jpe;png;gif;bmp;svg;tiff;tif;webp;heic;heif;avif"
  },
  "openedAt": 1797858256683
}
```

### 12:04:17.025   <-  Alice           documentOpen

```json
{
  "type": "documentOpen",
  "data": {
    "type": "open",
    "status": "ok",
    "data": {
      "Editor.bin": "http://127.0.0.1:8080/cache/files/data/drivemxx88o0o-word/Editor.bin/Editor.bin?md5=24qVBW6CUGLmnhnro8Wcgw&expires=1800449249&shardkey=drivemxx88o0o-word&filename=Editor.bin",
      "media/image1.png": "http://127.0.0.1:8080/cache/files/data/drivemxx88o0o-word/media/image1.png/image1.png?md5=Kx0V42FgRPiVXOp58Dg9oQ&expires=1800449249&shardkey=drivemxx88o0o-word&filename=image1.png"
    },
    "openedAt": 1797858256683
  }
}
```

### 12:04:17.031   ->  Alice           clientLog

```json
{
  "type": "clientLog",
  "level": "debug",
  "msg": "onDownloadFile time:4"
}
```

### 12:04:17.121   ->  Alice           clientLog

```json
{
  "type": "clientLog",
  "level": "debug",
  "msg": "onOpenDocument time:88"
}
```

### 12:04:17.223   ->  Alice           clientLog

```json
{
  "type": "clientLog",
  "level": "debug",
  "msg": "onLoadFonts time:103"
}
```

### 12:04:17.458   ->  Alice           getMessages

```json
{
  "type": "getMessages"
}
```

### 12:04:17.459   ->  Alice           clientLog

```json
{
  "type": "clientLog",
  "level": "debug",
  "msg": "onDocumentContentReady time:4091 memory:{\"totalJSHeapSize\":97400000,\"usedJSHeapSize\":76600000,\"jsHeapSizeLimit\":3760000000}"
}
```

### 12:04:17.460   <-  Alice           message

```json
{
  "type": "message"
}
```

### 12:04:24.366   ->  Alice           isSaveLock

```json
{
  "type": "isSaveLock",
  "syncChangesIndex": 0
}
```

### 12:04:24.368   <-  Alice           saveLock

```json
{
  "type": "saveLock",
  "saveLock": false
}
```

### 12:04:25.872   ->  Alice           unSaveLock

```json
{
  "type": "unSaveLock"
}
```

### 12:04:25.873   <-  Alice           unSaveLock

```json
{
  "type": "unSaveLock",
  "index": -1,
  "time": -1,
  "syncChangesIndex": -1
}
```
