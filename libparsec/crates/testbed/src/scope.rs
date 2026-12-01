// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

use std::{future::Future, sync::Arc};

use libparsec_types::prelude::*;

use crate::{TestbedEnv, TestbedTimeToLive, test_drop_testbed, test_new_testbed};

/// Keep track of testbed's lifetime, don't drop this before the test is done !
pub struct TestbedScope {
    pub env: Arc<TestbedEnv>,
}

pub enum Run {
    WithServer,
    WithoutServer,
}

impl TestbedScope {
    pub async fn start(template: &str, with_server: Run) -> Self {
        let server_addr = match with_server {
            Run::WithServer => Some(get_testbed_server_addr()),
            Run::WithoutServer => None,
        };
        let env = test_new_testbed(
            template,
            server_addr.as_ref(),
            // Time-to-live used by the testbed server to garbage-collect the envs.
            // This is only used when the test has failed, otherwise the test's
            // teardown explicitly tells the testbed server to cleanup the env.
            TestbedTimeToLive::Limited { seconds: 60 },
        )
        .await
        .expect("cannot start testbed scope");
        Self { env }
    }

    pub async fn stop(self) {
        test_drop_testbed(&self.env.discriminant_dir)
            .await
            .expect("cannot stop testbed scope");
    }

    pub async fn run_with_server<F, Fut>(template: &str, cb: F)
    where
        F: FnOnce(Arc<TestbedEnv>) -> Fut,
        Fut: Future<Output = ()>,
    {
        let scope = Self::start(template, Run::WithServer).await;
        // TODO: handle async panic
        cb(scope.env.clone()).await;
        // Note in case `cb` panics we won't be able to cleanup the testbed env :'(
        // This is "ok enough" considering:
        // - Using `std::panic::{catch_unwind, resume_unwind}` is cumbersome with async closure
        // - Panic only occurs when a test fails, so at most once per run (unless
        //   `--keep-going` is used, but that's a corner case ^^).
        // Hence leak should be small: the testbed server garbage-collects the
        // testbed env once its 60s time-to-live is over.
        scope.stop().await;
    }

    pub async fn run<F, Fut>(template: &str, cb: F)
    where
        F: FnOnce(Arc<TestbedEnv>) -> Fut,
        Fut: Future<Output = ()>,
    {
        let scope = Self::start(template, Run::WithoutServer).await;
        // TODO: handle async panic
        cb(scope.env.clone()).await;
        // Note in case `cb` panics we won't be able to cleanup the testbed env :'(
        // This is "ok enough" considering:
        // - Using `std::panic::{catch_unwind, resume_unwind}` is cumbersome with async closure
        // - Panic only occurs when a test fails, so at most once per run (unless
        //   `--keep-going` is used, but that's a corner case ^^).
        // Hence leak should be small: the testbed server garbage-collects the
        // testbed env once its 60s time-to-live is over.
        scope.stop().await;
    }
}

fn get_testbed_server_addr() -> ParsecAddr {
    match std::env::var("TESTBED_SERVER") {
        Ok(s) => s.parse().unwrap_or_else(|err| {
            panic!("Invalid `TESTBED_SERVER={s}` environ variable: {err}");
        }),
        // Default to what uses `./make.py rts` (i.e. `parsec3://localhost:6770?no_ssl=true`)
        Err(_) => ParsecAddr::new("localhost".to_string(), Some(6770), false),
    }
}
