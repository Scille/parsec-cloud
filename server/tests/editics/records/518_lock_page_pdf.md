## Info

- Timestamp: 2026-12-17T14:17:32.838Z
- OnlyOffice version: 9.3.0 (build 138)
- Document: pdfDocument.pdf (pdf)
- Scenario:
  1. Alice rotates page 1.
  2. Rotating a page takes a Page lock (`type: 2`) whose block carries only
     `objId` + `guid` (no `pageId`, unlike PDF Object locks).

## Events

### 14:17:20.408       Alice           [Transport WebSocket] ws-open

```json
"ws://127.0.0.1:8080/9.3.0-7e6c93b781d07ed30c06ed323fff6109/web-apps/apps/pdfeditor/main/../../../../doc/drivemxrn8ego-pdf/c/?shardkey=drivemxrn8ego-pdf&EIO=4&transport=websocket"
```

### 14:17:20.412   <-  Alice           [Transport Engine.IO] open

```json
{
  "eio": "open",
  "payload": {
    "sid": "DPS8C499A4SKpTCmAAB8",
    "upgrades": [],
    "pingInterval": 25000,
    "pingTimeout": 20000,
    "maxPayload": 100000000
  }
}
```

### 14:17:20.427   <-  Alice           license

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

### 14:17:20.509   ->  Alice           auth

```json
{
  "type": "auth",
  "docid": "drivemxrn8ego-pdf",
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
    "id": "drivemxrn8ego-pdf",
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
  "time": 2945,
  "supportAuthChangesAck": true
}
```

### 14:17:20.527   <-  Alice           auth

```json
{
  "type": "auth",
  "result": 1,
  "sessionId": "ez8KoZMCdkQKsnjHAAB9",
  "sessionTimeConnect": 1797517040427,
  "participants": [
    {
      "id": "de10a11cec00100000000000000000001",
      "idOriginal": "de10a11cec0010000000000000000000",
      "username": "Alice",
      "indexUser": 1,
      "view": false,
      "connectionId": "ez8KoZMCdkQKsnjHAAB9",
      "isCloseCoAuthoring": false,
      "isLiveViewer": false,
      "encrypted": false
    }
  ],
  "locks": {},
  "indexUser": 1,
  "hasForgotten": false,
  "jwt": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJkb2N1bWVudCI6eyJrZXkiOiJkcml2ZW14cm44ZWdvLXBkZiIsInBlcm1pc3Npb25zIjp7ImVkaXQiOnRydWV9LCJkc19lbmNyeXB0ZWQiOmZhbHNlfSwiZWRpdG9yQ29uZmlnIjp7InVzZXIiOnsiaWQiOiJkZTEwYTExY2VjMDAxMDAwMDAwMDAwMDAwMDAwMDAwMCIsIm5hbWUiOiJBbGljZSIsImluZGV4IjoxfSwiZHNfaXNDbG9zZUNvQXV0aG9yaW5nIjpmYWxzZSwiZHNfc2Vzc2lvblRpbWVDb25uZWN0IjoxNzk3NTE3MDQwNDI3fSwiaWF0IjoxNzk3NTE3MDQwLCJleHAiOjE4MDAxMDkwNDB9.nGBEaOuNypw_qMp2425iS9dxBH5pITGVGTBJAnYry1k",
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
  "openedAt": 1797520640516
}
```

### 14:17:20.577   <-  Alice           documentOpen

```json
{
  "type": "documentOpen",
  "data": {
    "type": "open",
    "status": "ok",
    "data": {
      "origin.pdf": "http://127.0.0.1:8080/cache/files/data/drivemxrn8ego-pdf/origin.pdf/origin.pdf?md5=yvj-8YL8rTJwzISXrsHzQA&expires=1800111633&shardkey=drivemxrn8ego-pdf&filename=origin.pdf"
    },
    "openedAt": 1797520640516
  }
}
```

### 14:17:20.583   ->  Alice           clientLog

```json
{
  "type": "clientLog",
  "level": "debug",
  "msg": "onDownloadFile time:4"
}
```

### 14:17:20.750   ->  Alice           clientLog

```json
{
  "type": "clientLog",
  "level": "debug",
  "msg": "onOpenDocument time:45"
}
```

### 14:17:21.007   ->  Alice           cursor

```json
{
  "type": "cursor",
  "cursor": ""
}
```

### 14:17:21.058   ->  Alice           getMessages

```json
{
  "type": "getMessages"
}
```

### 14:17:21.058   ->  Alice           clientLog

```json
{
  "type": "clientLog",
  "level": "debug",
  "msg": "onDocumentContentReady time:3465 memory:{\"totalJSHeapSize\":76600000,\"usedJSHeapSize\":60300000,\"jsHeapSizeLimit\":3760000000}"
}
```

### 14:17:21.059   <-  Alice           message

```json
{
  "type": "message"
}
```

### 14:17:29.831   ->  Alice           getLock

```json
{
  "type": "getLock",
  "block": [
    {
      "type": 2,
      "objId": "282",
      "guid": "282"
    }
  ]
}
```

### 14:17:29.832   <-  Alice           getLock

```json
{
  "type": "getLock",
  "locks": {
    "282": {
      "time": 1797517049832,
      "user": "de10a11cec00100000000000000000001",
      "block": {
        "type": 2,
        "objId": "282",
        "guid": "282"
      }
    }
  }
}
```
