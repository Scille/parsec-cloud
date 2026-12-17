## Info

- Timestamp: 2026-12-17T13:45:11.416Z
- OnlyOffice version: 9.3.0 (build 138)
- Document: spreadsheet.xlsx (cell)
- Scenario:
  1. Alice opens the Insert tab, unfolds the toolbar's "More" overflow menu and
     clicks "Header & Footer".
  2. The editor asks for a lock whose `rangeOrObjectId` is the string
     `"headerFooterEdit"` (a non-cell object lock, not a `{c1,r1,c2,r2}` cell
     range). This used to be rejected by the editics server with HTTP 415
     (closing the whole document on the client side).

## Events

### 13:44:58.265       Alice           [Transport WebSocket] ws-open

```json
"ws://127.0.0.1:8080/9.3.0-7e6c93b781d07ed30c06ed323fff6109/web-apps/apps/spreadsheeteditor/main/../../../../doc/drivemxrm2rtl-cell/c/?shardkey=drivemxrm2rtl-cell&EIO=4&transport=websocket"
```

### 13:44:58.269   <-  Alice           [Transport Engine.IO] open

```json
{
  "eio": "open",
  "payload": {
    "sid": "lEckCtnBgPbM3qJdAAAY",
    "upgrades": [],
    "pingInterval": 25000,
    "pingTimeout": 20000,
    "maxPayload": 100000000
  }
}
```

### 13:44:58.279   <-  Alice           license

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

### 13:44:58.442   ->  Alice           auth

```json
{
  "type": "auth",
  "docid": "drivemxrm2rtl-cell",
  "documentCallbackUrl": "http://host.containers.internal:8091/callback",
  "token": "fghhfgsjdgfjs",
  "user": {
    "id": "de10a11cec0010000000000000000000",
    "username": "Alice",
    "firstname": null,
    "lastname": null,
    "indexUser": -1
  },
  "editorType": 1,
  "lastOtherSaveTime": -1,
  "block": [],
  "sessionId": null,
  "sessionTimeConnect": null,
  "sessionTimeIdle": 0,
  "documentFormatSave": 257,
  "isCloseCoAuthoring": false,
  "openCmd": {
    "c": "open",
    "id": "drivemxrm2rtl-cell",
    "userid": "de10a11cec0010000000000000000000",
    "format": "xlsx",
    "url": "http://host.containers.internal:8091/spreadsheet.xlsx",
    "title": "spreadsheet.xlsx",
    "lcid": 9,
    "nobase64": true,
    "outputformat": 8194,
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
  "coEditingMode": "fast",
  "time": 3147,
  "supportAuthChangesAck": true
}
```

### 13:44:58.460   <-  Alice           auth

```json
{
  "type": "auth",
  "result": 1,
  "sessionId": "o2SY2zYqic1kKm6JAAAZ",
  "sessionTimeConnect": 1797515098279,
  "participants": [
    {
      "id": "de10a11cec00100000000000000000001",
      "idOriginal": "de10a11cec0010000000000000000000",
      "username": "Alice",
      "indexUser": 1,
      "view": false,
      "connectionId": "o2SY2zYqic1kKm6JAAAZ",
      "isCloseCoAuthoring": false,
      "isLiveViewer": false,
      "encrypted": false
    }
  ],
  "locks": [],
  "indexUser": 1,
  "hasForgotten": false,
  "jwt": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJkb2N1bWVudCI6eyJrZXkiOiJkcml2ZW14cm0ycnRsLWNlbGwiLCJwZXJtaXNzaW9ucyI6eyJlZGl0Ijp0cnVlfSwiZHNfZW5jcnlwdGVkIjpmYWxzZX0sImVkaXRvckNvbmZpZyI6eyJ1c2VyIjp7ImlkIjoiZGUxMGExMWNlYzAwMTAwMDAwMDAwMDAwMDAwMDAwMDAiLCJuYW1lIjoiQWxpY2UiLCJpbmRleCI6MX0sImRzX2lzQ2xvc2VDb0F1dGhvcmluZyI6ZmFsc2UsImRzX3Nlc3Npb25UaW1lQ29ubmVjdCI6MTc5NzUxNTA5ODI3OX0sImlhdCI6MTc5NzUxNTA5OCwiZXhwIjoxODAwMTA3MDk4fQ.KE93nx7GM7OpW0Xd3k0KRbfR30OC7I4ReGOfcn91KAE",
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
  "openedAt": 1797518698448
}
```

### 13:44:58.517   <-  Alice           documentOpen

```json
{
  "type": "documentOpen",
  "data": {
    "type": "open",
    "status": "ok",
    "data": {
      "Editor.bin": "http://127.0.0.1:8080/cache/files/data/drivemxrm2rtl-cell/Editor.bin/Editor.bin?md5=akTKXF3wo4gKt83LSsjS7A&expires=1800109691&shardkey=drivemxrm2rtl-cell&filename=Editor.bin"
    },
    "openedAt": 1797518698448
  }
}
```

### 13:44:58.523   ->  Alice           clientLog

```json
{
  "type": "clientLog",
  "level": "debug",
  "msg": "onDownloadFile time:4"
}
```

### 13:44:58.630   ->  Alice           clientLog

```json
{
  "type": "clientLog",
  "level": "debug",
  "msg": "onOpenDocument time:45"
}
```

### 13:44:58.737   ->  Alice           clientLog

```json
{
  "type": "clientLog",
  "level": "debug",
  "msg": "onLoadFonts time:107"
}
```

### 13:44:58.886   ->  Alice           getMessages

```json
{
  "type": "getMessages"
}
```

### 13:44:58.886   ->  Alice           clientLog

```json
{
  "type": "clientLog",
  "level": "debug",
  "msg": "onDocumentContentReady time:3585 memory:{\"totalJSHeapSize\":86400000,\"usedJSHeapSize\":76600000,\"jsHeapSizeLimit\":3760000000}"
}
```

### 13:44:58.886   ->  Alice           unLockDocument

```json
{
  "type": "unLockDocument",
  "isSave": false,
  "unlock": false,
  "deleteIndex": null,
  "releaseLocks": false
}
```

### 13:44:58.887   <-  Alice           message

```json
{
  "type": "message"
}
```

### 13:44:58.923   ->  Alice           cursor

```json
{
  "type": "cursor",
  "cursor": ",27;AgAAADYAABAAAAAwACwAMAAsADAALAAwACwA"
}
```

### 13:44:59.943   ->  Alice           cursor

```json
{
  "type": "cursor",
  "cursor": ",27;AgAAADYAABAAAAAwACwAMAAsADAALAAwACwA"
}
```

### 13:45:08.378   ->  Alice           getLock

```json
{
  "type": "getLock",
  "block": [
    {
      "sheetId": "6",
      "type": 2,
      "subType": null,
      "guid": "3a5d661c-191e-14d9-8aa3-18f6b88f4c66",
      "rangeOrObjectId": "headerFooterEdit"
    }
  ]
}
```

### 13:45:08.379   <-  Alice           getLock

```json
{
  "type": "getLock",
  "locks": {
    "3a5d661c-191e-14d9-8aa3-18f6b88f4c66": {
      "time": 1797515108379,
      "user": "de10a11cec00100000000000000000001",
      "block": {
        "sheetId": "6",
        "type": 2,
        "subType": null,
        "guid": "3a5d661c-191e-14d9-8aa3-18f6b88f4c66",
        "rangeOrObjectId": "headerFooterEdit"
      }
    }
  }
}
```
