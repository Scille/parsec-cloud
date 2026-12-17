## Info

- Timestamp: 2026-12-17T14:19:38.905Z
- OnlyOffice version: 9.3.0 (build 138)
- Document: presentation.pptx (slide)
- Scenario:
  1. Alice adds the custom document property `AgentProperty`.
  2. The editor locks the document properties with a block carrying both `val`
     and `objId` (`{type, val, guid, objId}`).

## Events

### 14:19:25.035       Alice           [Transport WebSocket] ws-open

```json
"ws://127.0.0.1:8080/9.3.0-7e6c93b781d07ed30c06ed323fff6109/web-apps/apps/presentationeditor/main/../../../../doc/drivemxrnb2bh-slide/c/?shardkey=drivemxrnb2bh-slide&EIO=4&transport=websocket"
```

### 14:19:25.040   <-  Alice           [Transport Engine.IO] open

```json
{
  "eio": "open",
  "payload": {
    "sid": "tLsvrvDkGA5kPKFcAACI",
    "upgrades": [],
    "pingInterval": 25000,
    "pingTimeout": 20000,
    "maxPayload": 100000000
  }
}
```

### 14:19:25.075   <-  Alice           license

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

### 14:19:25.245   ->  Alice           auth

```json
{
  "type": "auth",
  "docid": "drivemxrnb2bh-slide",
  "documentCallbackUrl": "http://host.containers.internal:8093/callback",
  "token": "fghhfgsjdgfjs",
  "user": {
    "id": "de10a11cec0010000000000000000000",
    "username": "Alice",
    "firstname": null,
    "lastname": null,
    "indexUser": -1
  },
  "editorType": 2,
  "lastOtherSaveTime": -1,
  "block": [],
  "sessionId": null,
  "sessionTimeConnect": null,
  "sessionTimeIdle": 0,
  "documentFormatSave": 129,
  "isCloseCoAuthoring": false,
  "openCmd": {
    "c": "open",
    "id": "drivemxrnb2bh-slide",
    "userid": "de10a11cec0010000000000000000000",
    "format": "pptx",
    "url": "http://host.containers.internal:8093/presentation.pptx",
    "title": "presentation.pptx",
    "nobase64": true,
    "outputformat": 8195,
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
  "time": 3420,
  "supportAuthChangesAck": true
}
```

### 14:19:25.261   <-  Alice           auth

```json
{
  "type": "auth",
  "result": 1,
  "sessionId": "BcrucmsKa-Isc5DpAACJ",
  "sessionTimeConnect": 1797517165075,
  "participants": [
    {
      "id": "de10a11cec00100000000000000000001",
      "idOriginal": "de10a11cec0010000000000000000000",
      "username": "Alice",
      "indexUser": 1,
      "view": false,
      "connectionId": "BcrucmsKa-Isc5DpAACJ",
      "isCloseCoAuthoring": false,
      "isLiveViewer": false,
      "encrypted": false
    }
  ],
  "locks": [],
  "indexUser": 1,
  "hasForgotten": false,
  "jwt": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJkb2N1bWVudCI6eyJrZXkiOiJkcml2ZW14cm5iMmJoLXNsaWRlIiwicGVybWlzc2lvbnMiOnsiZWRpdCI6dHJ1ZX0sImRzX2VuY3J5cHRlZCI6ZmFsc2V9LCJlZGl0b3JDb25maWciOnsidXNlciI6eyJpZCI6ImRlMTBhMTFjZWMwMDEwMDAwMDAwMDAwMDAwMDAwMDAwIiwibmFtZSI6IkFsaWNlIiwiaW5kZXgiOjF9LCJkc19pc0Nsb3NlQ29BdXRob3JpbmciOmZhbHNlLCJkc19zZXNzaW9uVGltZUNvbm5lY3QiOjE3OTc1MTcxNjUwNzV9LCJpYXQiOjE3OTc1MTcxNjUsImV4cCI6MTgwMDEwOTE2NX0.wc-8jI9nTE8AZSdUgaRJ7vSmviMwF0Wy0eU5hI7dS10",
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
  "openedAt": 1797520765250
}
```

### 14:19:25.342   <-  Alice           documentOpen

```json
{
  "type": "documentOpen",
  "data": {
    "type": "open",
    "status": "ok",
    "data": {
      "Editor.bin": "http://127.0.0.1:8080/cache/files/data/drivemxrnb2bh-slide/Editor.bin/Editor.bin?md5=g6AgTqs3RArkWoWohQ9Lgg&expires=1800111758&shardkey=drivemxrnb2bh-slide&filename=Editor.bin"
    },
    "openedAt": 1797520765250
  }
}
```

### 14:19:25.376   ->  Alice           clientLog

```json
{
  "type": "clientLog",
  "level": "debug",
  "msg": "onDownloadFile time:9"
}
```

### 14:19:25.489   ->  Alice           clientLog

```json
{
  "type": "clientLog",
  "level": "debug",
  "msg": "onOpenDocument time:113"
}
```

### 14:19:25.591   ->  Alice           clientLog

```json
{
  "type": "clientLog",
  "level": "debug",
  "msg": "onLoadFonts time:102"
}
```

### 14:19:25.990   ->  Alice           getMessages

```json
{
  "type": "getMessages"
}
```

### 14:19:25.990   ->  Alice           clientLog

```json
{
  "type": "clientLog",
  "level": "debug",
  "msg": "onDocumentContentReady time:4148 memory:{\"totalJSHeapSize\":116000000,\"usedJSHeapSize\":97400000,\"jsHeapSizeLimit\":3760000000}"
}
```

### 14:19:25.991   <-  Alice           message

```json
{
  "type": "message"
}
```

### 14:19:33.900   ->  Alice           getLock

```json
{
  "type": "getLock",
  "block": [
    {
      "type": 1,
      "val": "4",
      "guid": "4",
      "objId": "4"
    }
  ]
}
```

### 14:19:33.902   <-  Alice           getLock

```json
{
  "type": "getLock",
  "locks": {
    "4": {
      "time": 1797517173900,
      "user": "de10a11cec00100000000000000000001",
      "block": {
        "type": 1,
        "val": "4",
        "guid": "4",
        "objId": "4"
      }
    }
  }
}
```

### 14:19:34.931   ->  Alice           isSaveLock

```json
{
  "type": "isSaveLock",
  "syncChangesIndex": 0
}
```

### 14:19:34.932   <-  Alice           saveLock

```json
{
  "type": "saveLock",
  "saveLock": false
}
```

### 14:19:34.934   ->  Alice           saveChanges

```json
{
  "type": "saveChanges",
  "changes": "[\"68;AgAAADEA//8BAIg1qKnj9QEAuAEAAAEAAAAAAAAAAAAAAAAAAAAAAAAA9v///xIAAAA5AC4AMwAuADAALgAxADMAOAA=\",\"155;AgAAADQAAAD9CAEAAAAAAQAAAAAAAAAAewAAAPoAJgAAAHsARAA1AEMARABEADUAMAA1AC0AMgBFADkAQwAtADEAMAAxAEIALQA5ADMAOQA3AC0AMAA4ADAAMAAyAEIAMgBDAEYAOQBBAEUAfQACDQAAAEEAZwBlAG4AdABQAHIAbwBwAGUAcgB0AHkA+wAEAAAA+gAA+wAAAAA=\"]",
  "startSaveChanges": true,
  "endSaveChanges": true,
  "isCoAuthoring": false,
  "isExcel": false,
  "deleteIndex": null,
  "excelAdditionalInfo": "{\"UserId\":\"de10a11cec00100000000000000000001\",\"UserShortId\":\"de10a11cec0010000000000000000000\",\"CursorInfo\":\"10;AgAAADMAAAAAAA==\"}",
  "unlock": false,
  "releaseLocks": false
}
```

### 14:19:34.940   <-  Alice           unSaveLock

```json
{
  "type": "unSaveLock",
  "index": 0,
  "time": 1797517174000,
  "syncChangesIndex": 2
}
```
