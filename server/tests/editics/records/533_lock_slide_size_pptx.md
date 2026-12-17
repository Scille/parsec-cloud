## Info

- Timestamp: 2026-12-17T14:19:20.969Z
- OnlyOffice version: 9.3.0 (build 138)
- Document: presentation.pptx (slide)
- Scenario:
  1. Alice applies the current slide size.
  2. The editor locks the presentation-wide slide size with a `val`-only block
     (`{type, val, guid}`, without `slideId`/`objId`).

## Events

### 14:19:06.976       Alice           [Transport WebSocket] ws-open

```json
"ws://127.0.0.1:8080/9.3.0-7e6c93b781d07ed30c06ed323fff6109/web-apps/apps/presentationeditor/main/../../../../doc/drivemxrnaokp-slide/c/?shardkey=drivemxrnaokp-slide&EIO=4&transport=websocket"
```

### 14:19:06.980   <-  Alice           [Transport Engine.IO] open

```json
{
  "eio": "open",
  "payload": {
    "sid": "0XwCeVRzkNJXPNxIAACG",
    "upgrades": [],
    "pingInterval": 25000,
    "pingTimeout": 20000,
    "maxPayload": 100000000
  }
}
```

### 14:19:07.010   <-  Alice           license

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

### 14:19:07.131   ->  Alice           auth

```json
{
  "type": "auth",
  "docid": "drivemxrnaokp-slide",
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
    "id": "drivemxrnaokp-slide",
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
  "time": 3174,
  "supportAuthChangesAck": true
}
```

### 14:19:07.150   <-  Alice           auth

```json
{
  "type": "auth",
  "result": 1,
  "sessionId": "BITWepz-TwZXU4pzAACH",
  "sessionTimeConnect": 1797517147009,
  "participants": [
    {
      "id": "de10a11cec00100000000000000000001",
      "idOriginal": "de10a11cec0010000000000000000000",
      "username": "Alice",
      "indexUser": 1,
      "view": false,
      "connectionId": "BITWepz-TwZXU4pzAACH",
      "isCloseCoAuthoring": false,
      "isLiveViewer": false,
      "encrypted": false
    }
  ],
  "locks": [],
  "indexUser": 1,
  "hasForgotten": false,
  "jwt": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJkb2N1bWVudCI6eyJrZXkiOiJkcml2ZW14cm5hb2twLXNsaWRlIiwicGVybWlzc2lvbnMiOnsiZWRpdCI6dHJ1ZX0sImRzX2VuY3J5cHRlZCI6ZmFsc2V9LCJlZGl0b3JDb25maWciOnsidXNlciI6eyJpZCI6ImRlMTBhMTFjZWMwMDEwMDAwMDAwMDAwMDAwMDAwMDAwIiwibmFtZSI6IkFsaWNlIiwiaW5kZXgiOjF9LCJkc19pc0Nsb3NlQ29BdXRob3JpbmciOmZhbHNlLCJkc19zZXNzaW9uVGltZUNvbm5lY3QiOjE3OTc1MTcxNDcwMDl9LCJpYXQiOjE3OTc1MTcxNDcsImV4cCI6MTgwMDEwOTE0N30.vsNuOucghxViBaheIdb8Gdda8FPfv4RwEwwNI29mrlI",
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
  "openedAt": 1797520747137
}
```

### 14:19:07.225   <-  Alice           documentOpen

```json
{
  "type": "documentOpen",
  "data": {
    "type": "open",
    "status": "ok",
    "data": {
      "Editor.bin": "http://127.0.0.1:8080/cache/files/data/drivemxrnaokp-slide/Editor.bin/Editor.bin?md5=mZWV16K64IvHhL9K_ipaVg&expires=1800111740&shardkey=drivemxrnaokp-slide&filename=Editor.bin"
    },
    "openedAt": 1797520747137
  }
}
```

### 14:19:07.272   ->  Alice           clientLog

```json
{
  "type": "clientLog",
  "level": "debug",
  "msg": "onDownloadFile time:11"
}
```

### 14:19:07.377   ->  Alice           clientLog

```json
{
  "type": "clientLog",
  "level": "debug",
  "msg": "onOpenDocument time:105"
}
```

### 14:19:07.478   ->  Alice           clientLog

```json
{
  "type": "clientLog",
  "level": "debug",
  "msg": "onLoadFonts time:101"
}
```

### 14:19:07.834   ->  Alice           getMessages

```json
{
  "type": "getMessages"
}
```

### 14:19:07.834   ->  Alice           clientLog

```json
{
  "type": "clientLog",
  "level": "debug",
  "msg": "onDocumentContentReady time:3860 memory:{\"totalJSHeapSize\":116000000,\"usedJSHeapSize\":97400000,\"jsHeapSizeLimit\":3760000000}"
}
```

### 14:19:07.835   <-  Alice           message

```json
{
  "type": "message"
}
```

### 14:19:15.868   ->  Alice           getLock

```json
{
  "type": "getLock",
  "block": [
    {
      "type": 2,
      "val": "10",
      "guid": "10"
    }
  ]
}
```

### 14:19:15.869   <-  Alice           getLock

```json
{
  "type": "getLock",
  "locks": {
    "10": {
      "time": 1797517155869,
      "user": "de10a11cec00100000000000000000001",
      "block": {
        "type": 2,
        "val": "10",
        "guid": "10"
      }
    }
  }
}
```

### 14:19:16.907   ->  Alice           isSaveLock

```json
{
  "type": "isSaveLock",
  "syncChangesIndex": 0
}
```

### 14:19:16.908   <-  Alice           saveLock

```json
{
  "type": "saveLock",
  "saveLock": false
}
```

### 14:19:16.910   ->  Alice           saveChanges

```json
{
  "type": "saveChanges",
  "changes": "[\"68;AgAAADEA//8BAIg1qKnj9QEA/gAAAAQAAAAAAAAAAAAAAAAAAAAAAAAA9v///xIAAAA5AC4AMwAuADAALgAxADMAOAA=\",\"34;AgAAADEAAQABAAYAAAAxAF8AMQAAAKwEBgAAADEAXwAxAA==\",\"22;BgAAADEAXwAxAAEArAQEAAAAAAm6AA==\",\"22;BgAAADEAXwAxAAIArAQEAAAAEKVoAA==\",\"32;AgAAADMAAwA6AAAAAAAGAAAAMQBfADEABAAAADkAMAA=\"]",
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

### 14:19:16.916   <-  Alice           unSaveLock

```json
{
  "type": "unSaveLock",
  "index": 0,
  "time": 1797517156000,
  "syncChangesIndex": 5
}
```
