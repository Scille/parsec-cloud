## Info

- Timestamp: 2026-12-17T14:17:48.962Z
- OnlyOffice version: 9.3.0 (build 138)
- Document: pdfDocument.pdf (pdf)
- Scenario:
  1. The PDF editor takes a Document lock (`type: 3`) when pages from another
     PDF are merged into the current document. That block carries only
     `objId` + `guid`.
  2. Merging pages through the real UI requires copying pages through the
     system clipboard, which is not reliably drivable in headless Chromium, so
     the scenario calls the document server's own `DocsCoApi.askLock` with the
     exact block the merge path produces. The `getLock` frame is still a
     genuine OnlyOffice protocol frame.

## Events

### 14:17:36.535       Alice           [Transport WebSocket] ws-open

```json
"ws://127.0.0.1:8080/9.3.0-7e6c93b781d07ed30c06ed323fff6109/web-apps/apps/pdfeditor/main/../../../../doc/drivemxrn8qus-pdf/c/?shardkey=drivemxrn8qus-pdf&EIO=4&transport=websocket"
```

### 14:17:36.538   <-  Alice           [Transport Engine.IO] open

```json
{
  "eio": "open",
  "payload": {
    "sid": "pF0bSnw3Am171YTBAAB-",
    "upgrades": [],
    "pingInterval": 25000,
    "pingTimeout": 20000,
    "maxPayload": 100000000
  }
}
```

### 14:17:36.550   <-  Alice           license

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

### 14:17:36.620   ->  Alice           auth

```json
{
  "type": "auth",
  "docid": "drivemxrn8qus-pdf",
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
    "id": "drivemxrn8qus-pdf",
    "userid": "de10a11cec0010000000000000000000",
    "format": "pdf",
    "url": "http://host.containers.internal:8091/pdfDocument.pdf",
    "title": "pdfDocument.pdf",
    "nobase64": true,
    "convertToOrigin": ".pdf.xps.oxps.djvu",
    "oformAsPdf": true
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
  "time": 2996,
  "supportAuthChangesAck": true
}
```

### 14:17:36.634   <-  Alice           auth

```json
{
  "type": "auth",
  "result": 1,
  "sessionId": "INr-9bu5BwYw-LuwAAB_",
  "sessionTimeConnect": 1797517056550,
  "participants": [
    {
      "id": "de10a11cec00100000000000000000001",
      "idOriginal": "de10a11cec0010000000000000000000",
      "username": "Alice",
      "indexUser": 1,
      "view": false,
      "connectionId": "INr-9bu5BwYw-LuwAAB_",
      "isCloseCoAuthoring": false,
      "isLiveViewer": false,
      "encrypted": false
    }
  ],
  "locks": {},
  "indexUser": 1,
  "hasForgotten": false,
  "jwt": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJkb2N1bWVudCI6eyJrZXkiOiJkcml2ZW14cm44cXVzLXBkZiIsInBlcm1pc3Npb25zIjp7ImVkaXQiOnRydWV9LCJkc19lbmNyeXB0ZWQiOmZhbHNlfSwiZWRpdG9yQ29uZmlnIjp7InVzZXIiOnsiaWQiOiJkZTEwYTExY2VjMDAxMDAwMDAwMDAwMDAwMDAwMDAwMCIsIm5hbWUiOiJBbGljZSIsImluZGV4IjoxfSwiZHNfaXNDbG9zZUNvQXV0aG9yaW5nIjpmYWxzZSwiZHNfc2Vzc2lvblRpbWVDb25uZWN0IjoxNzk3NTE3MDU2NTUwfSwiaWF0IjoxNzk3NTE3MDU2LCJleHAiOjE4MDAxMDkwNTZ9.3nUbikAKD5mpyHz3GlQ_Ew0C2coQPj5Um3S79tI4RV4",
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
  "openedAt": 1797520656625
}
```

### 14:17:36.684   <-  Alice           documentOpen

```json
{
  "type": "documentOpen",
  "data": {
    "type": "open",
    "status": "ok",
    "data": {
      "origin.pdf": "http://127.0.0.1:8080/cache/files/data/drivemxrn8qus-pdf/origin.pdf/origin.pdf?md5=JOorCcHn8ZTxqKzKb1jLaA&expires=1800111649&shardkey=drivemxrn8qus-pdf&filename=origin.pdf"
    },
    "openedAt": 1797520656625
  }
}
```

### 14:17:36.689   ->  Alice           clientLog

```json
{
  "type": "clientLog",
  "level": "debug",
  "msg": "onDownloadFile time:4"
}
```

### 14:17:36.877   ->  Alice           clientLog

```json
{
  "type": "clientLog",
  "level": "debug",
  "msg": "onOpenDocument time:48"
}
```

### 14:17:37.147   ->  Alice           cursor

```json
{
  "type": "cursor",
  "cursor": ""
}
```

### 14:17:37.201   ->  Alice           getMessages

```json
{
  "type": "getMessages"
}
```

### 14:17:37.201   ->  Alice           clientLog

```json
{
  "type": "clientLog",
  "level": "debug",
  "msg": "onDocumentContentReady time:3548 memory:{\"totalJSHeapSize\":76600000,\"usedJSHeapSize\":60300000,\"jsHeapSizeLimit\":3760000000}"
}
```

### 14:17:37.202   <-  Alice           message

```json
{
  "type": "message"
}
```

### 14:17:45.955   ->  Alice           getLock

```json
{
  "type": "getLock",
  "block": [
    {
      "type": 3,
      "objId": "pdf-document-lock",
      "guid": "pdf-document-lock"
    }
  ]
}
```

### 14:17:45.956   <-  Alice           getLock

```json
{
  "type": "getLock",
  "locks": {
    "pdf-document-lock": {
      "time": 1797517065956,
      "user": "de10a11cec00100000000000000000001",
      "block": {
        "type": 3,
        "objId": "pdf-document-lock",
        "guid": "pdf-document-lock"
      }
    }
  }
}
```
