// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

// `allow-unwrap-in-test` don't behave as expected, see:
// https://github.com/rust-lang/rust-clippy/issues/11119
#![allow(clippy::unwrap_used)]

use libparsec_tests_lite::prelude::*;

use super::authenticated_cmds;

// Request

pub fn req() {
    // Generated from Parsec 3.11.1-a.0+dev
    // Content:
    //   cmd: 'server_version'
    let raw: &[u8] = hex!("81a3636d64ae7365727665725f76657273696f6e").as_ref();

    let req = authenticated_cmds::server_version::Req {};

    println!("***expected: {:?}", req.dump().unwrap());

    let expected = authenticated_cmds::AnyCmdReq::ServerVersion(req);

    let data = authenticated_cmds::AnyCmdReq::load(raw).unwrap();

    p_assert_eq!(data, expected);

    // Also test serialization round trip
    let authenticated_cmds::AnyCmdReq::ServerVersion(req2) = data else {
        unreachable!()
    };

    let raw2 = req2.dump().unwrap();

    let data2 = authenticated_cmds::AnyCmdReq::load(&raw2).unwrap();

    p_assert_eq!(data2, expected);
}

// Responses

pub fn rep_ok() {
    // Generated from Parsec 3.11.1-a.0+dev
    // Content:
    //   status: 'ok'
    //   version: 'parsec/3.12'
    let raw: &[u8] =
        hex!("82a6737461747573a26f6ba776657273696f6eab7061727365632f332e3132").as_ref();
    let expected = authenticated_cmds::server_version::Rep::Ok {
        version: "parsec/3.12".to_owned(),
    };

    println!("***expected: {:?}", expected.dump().unwrap());

    let data = authenticated_cmds::server_version::Rep::load(raw).unwrap();

    p_assert_eq!(data, expected);

    // Also test serialization round trip
    let raw2 = data.dump().unwrap();

    let data2 = authenticated_cmds::server_version::Rep::load(&raw2).unwrap();

    p_assert_eq!(data2, expected);
}
