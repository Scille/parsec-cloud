## Info

- Timestamp: 2026-12-17T14:17:16.528Z
- OnlyOffice version: 9.3.0 (build 138)
- Document: pdfDocument.pdf (pdf)
- Scenario:
  1. Alice adds a sticky-note comment to page 1, then deletes it.
  2. Deleting a PDF annotation takes an Object lock (`type: 1`) whose block
     carries `pageId` + `objId` + `guid` (the PDF shape, not the spreadsheet
     `rangeOrObjectId` shape nor the presentation `slideId`/`objId` shape).

## Events

### 14:17:03.256       Alice           [Transport WebSocket] ws-open

```json
"ws://127.0.0.1:8080/9.3.0-7e6c93b781d07ed30c06ed323fff6109/web-apps/apps/pdfeditor/main/../../../../doc/drivemxrn814n-pdf/c/?shardkey=drivemxrn814n-pdf&EIO=4&transport=websocket"
```

### 14:17:03.260   <-  Alice           [Transport Engine.IO] open

```json
{
  "eio": "open",
  "payload": {
    "sid": "lJmmsZATPFeMrpT6AAB4",
    "upgrades": [],
    "pingInterval": 25000,
    "pingTimeout": 20000,
    "maxPayload": 100000000
  }
}
```

### 14:17:03.284   <-  Alice           license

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

### 14:17:03.359   ->  Alice           auth

```json
{
  "type": "auth",
  "docid": "drivemxrn814n-pdf",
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
    "id": "drivemxrn814n-pdf",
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
  "time": 3076,
  "supportAuthChangesAck": true
}
```

### 14:17:03.430   <-  Alice           auth

```json
{
  "type": "auth",
  "result": 1,
  "sessionId": "dIIzg8c2WJvuCNzYAAB5",
  "sessionTimeConnect": 1797517023283,
  "participants": [
    {
      "id": "de10a11cec00100000000000000000001",
      "idOriginal": "de10a11cec0010000000000000000000",
      "username": "Alice",
      "indexUser": 1,
      "view": false,
      "connectionId": "dIIzg8c2WJvuCNzYAAB5",
      "isCloseCoAuthoring": false,
      "isLiveViewer": false,
      "encrypted": false
    }
  ],
  "locks": {},
  "indexUser": 1,
  "hasForgotten": false,
  "jwt": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJkb2N1bWVudCI6eyJrZXkiOiJkcml2ZW14cm44MTRuLXBkZiIsInBlcm1pc3Npb25zIjp7ImVkaXQiOnRydWV9LCJkc19lbmNyeXB0ZWQiOmZhbHNlfSwiZWRpdG9yQ29uZmlnIjp7InVzZXIiOnsiaWQiOiJkZTEwYTExY2VjMDAxMDAwMDAwMDAwMDAwMDAwMDAwMCIsIm5hbWUiOiJBbGljZSIsImluZGV4IjoxfSwiZHNfaXNDbG9zZUNvQXV0aG9yaW5nIjpmYWxzZSwiZHNfc2Vzc2lvblRpbWVDb25uZWN0IjoxNzk3NTE3MDIzMjgzfSwiaWF0IjoxNzk3NTE3MDIzLCJleHAiOjE4MDAxMDkwMjN9.u_8DnQz7YIb9tgmrzIawbYxFCH87_wX60bGczxp__R0",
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
  "openedAt": 1797520623394
}
```

### 14:17:03.539   <-  Alice           documentOpen

```json
{
  "type": "documentOpen",
  "data": {
    "type": "open",
    "status": "ok",
    "data": {
      "origin.pdf": "http://127.0.0.1:8080/cache/files/data/drivemxrn814n-pdf/origin.pdf/origin.pdf?md5=wGvJj7rl0WvNkxn2Ei6-aw&expires=1800111616&shardkey=drivemxrn814n-pdf&filename=origin.pdf"
    },
    "openedAt": 1797520623394
  }
}
```

### 14:17:03.556   ->  Alice           clientLog

```json
{
  "type": "clientLog",
  "level": "debug",
  "msg": "onDownloadFile time:10"
}
```

### 14:17:03.619   ->  Alice           clientLog

```json
{
  "type": "clientLog",
  "level": "debug",
  "msg": "onOpenDocument time:62"
}
```

### 14:17:03.894   ->  Alice           cursor

```json
{
  "type": "cursor",
  "cursor": ""
}
```

### 14:17:03.950   ->  Alice           getMessages

```json
{
  "type": "getMessages"
}
```

### 14:17:03.951   ->  Alice           clientLog

```json
{
  "type": "clientLog",
  "level": "debug",
  "msg": "onDocumentContentReady time:3636 memory:{\"totalJSHeapSize\":76600000,\"usedJSHeapSize\":60300000,\"jsHeapSizeLimit\":3760000000}"
}
```

### 14:17:03.952   <-  Alice           message

```json
{
  "type": "message"
}
```

### 14:17:13.522   ->  Alice           getLock

```json
{
  "type": "getLock",
  "block": [
    {
      "type": 1,
      "pageId": "280",
      "objId": "1_1",
      "guid": "1_1"
    }
  ]
}
```

### 14:17:13.523   <-  Alice           getLock

```json
{
  "type": "getLock",
  "locks": {
    "1_1": {
      "time": 1797517033523,
      "user": "de10a11cec00100000000000000000001",
      "block": {
        "type": 1,
        "pageId": "280",
        "objId": "1_1",
        "guid": "1_1"
      }
    }
  }
}
```
