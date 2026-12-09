// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

use std::str::FromStr;

use pyo3::{
    exceptions::PyValueError,
    prelude::*,
    types::{PyType, PyTypeMethods},
};

// UUID based type

macro_rules! gen_uuid {
    ($class: ident) => {
        #[pymethods]
        impl $class {
            #[classmethod]
            fn from_bytes(
                _cls: ::pyo3::Bound<'_, ::pyo3::types::PyType>,
                bytes: &[u8],
            ) -> PyResult<Self> {
                libparsec_types::$class::try_from(bytes)
                    .map(Self)
                    .map_err(|e| ::pyo3::exceptions::PyValueError::new_err(e.to_string()))
            }

            #[classmethod]
            fn from_hex(
                _cls: ::pyo3::Bound<'_, ::pyo3::types::PyType>,
                hex: &str,
            ) -> PyResult<Self> {
                libparsec_types::$class::from_hex(hex)
                    .map(Self)
                    .map_err(|e| ::pyo3::exceptions::PyValueError::new_err(e.to_string()))
            }

            #[classmethod]
            #[pyo3(name = "new")]
            fn default(_cls: ::pyo3::Bound<'_, ::pyo3::types::PyType>) -> Self {
                Self(libparsec_types::$class::default())
            }

            #[getter]
            fn bytes(&self) -> &[u8] {
                &self.0.as_bytes()[..]
            }

            // Similar to the property `hex` but required by `pydantic` as it does not seems to like
            // using property instead of method
            fn to_hex(&self) -> String {
                self.0.hex()
            }

            #[getter]
            fn hex(&self) -> String {
                self.0.hex()
            }

            #[getter]
            fn int(&self) -> u128 {
                self.0.as_u128()
            }

            #[getter]
            fn hyphenated(&self) -> String {
                self.0.as_hyphenated().to_string()
            }

            #[classmethod]
            #[pyo3(name = "__get_pydantic_core_schema__")]
            fn get_pydantic_core_schema<'py>(
                cls: &Bound<'py, PyType>,
                _source_type: &Bound<'_, PyType>,
                _handler: &Bound<'py, PyAny>,
                py: Python<'py>,
            ) -> PyResult<Bound<'py, PyAny>> {
                use crate::pydantic_support::{
                    inner::CoreSchemaModule, str_like_serializer, str_like_validator,
                };
                let core_schema = CoreSchemaModule::new(py)?;

                let ser_schema = str_like_serializer!(core_schema, cls.getattr("to_hex")?, py)?;

                str_like_validator!(
                    core_schema,
                    cls,
                    ser = ser_schema,
                    der = cls.getattr("from_hex")?,
                    py
                )
            }
        }


        crate::pydantic_support::pydantic_json_schema!(
            $class,
            type = "string",
            format = "uuid",
            description = ::std::concat!("The ID of an ", ::std::stringify!($class)),
            examples = ["4263b5fb763b48e897bbef8228f71a45"]
        );
    };
}

crate::binding_utils::gen_py_wrapper_class_for_id!(
    VlobID,
    libparsec_types::VlobID,
    __repr__,
    __copy__,
    __deepcopy__,
    __str__,
    __richcmp__ ord,
    __hash__,
);

gen_uuid!(VlobID);

crate::binding_utils::gen_py_wrapper_class_for_id!(
    BlockID,
    libparsec_types::BlockID,
    __repr__,
    __copy__,
    __deepcopy__,
    __str__,
    __richcmp__ ord,
    __hash__,
);

gen_uuid!(BlockID);

crate::binding_utils::gen_py_wrapper_class_for_id!(
    ChunkID,
    libparsec_types::ChunkID,
    __repr__,
    __copy__,
    __deepcopy__,
    __str__,
    __richcmp__ ord,
    __hash__,
);

gen_uuid!(ChunkID);

#[pymethods]
impl ChunkID {
    #[classmethod]
    fn from_block_id(_cls: Bound<'_, PyType>, id: BlockID) -> Self {
        Self(libparsec_types::ChunkID::from(*id.0))
    }
}

crate::binding_utils::gen_py_wrapper_class_for_id!(
    SequesterServiceID,
    libparsec_types::SequesterServiceID,
    __repr__,
    __copy__,
    __deepcopy__,
    __str__,
    __richcmp__ ord,
    __hash__,
);
gen_uuid!(SequesterServiceID);

crate::binding_utils::gen_py_wrapper_class_for_id!(
    PKIEnrollmentID,
    libparsec_types::PKIEnrollmentID,
    __repr__,
    __copy__,
    __deepcopy__,
    __str__,
    __richcmp__ ord,
    __hash__,
);
gen_uuid!(PKIEnrollmentID);

crate::binding_utils::gen_py_wrapper_class_for_id!(
    AsyncEnrollmentID,
    libparsec_types::AsyncEnrollmentID,
    __repr__,
    __copy__,
    __deepcopy__,
    __str__,
    __richcmp__ ord,
    __hash__,
);
gen_uuid!(AsyncEnrollmentID);

crate::binding_utils::gen_py_wrapper_class_for_id!(
    GreetingAttemptID,
    libparsec_types::GreetingAttemptID,
    __repr__,
    __copy__,
    __deepcopy__,
    __str__,
    __richcmp__ ord,
    __hash__,
);
gen_uuid!(GreetingAttemptID);

crate::binding_utils::gen_py_wrapper_class_for_id!(
    AccountAuthMethodID,
    libparsec_types::AccountAuthMethodID,
    __repr__,
    __copy__,
    __deepcopy__,
    __str__,
    __richcmp__ ord,
    __hash__,
);
gen_uuid!(AccountAuthMethodID);

crate::binding_utils::gen_py_wrapper_class_for_id!(
    TOTPOpaqueKeyID,
    libparsec_types::TOTPOpaqueKeyID,
    __repr__,
    __copy__,
    __deepcopy__,
    __str__,
    __richcmp__ ord,
    __hash__,
);
gen_uuid!(TOTPOpaqueKeyID);

// Other ids

crate::binding_utils::gen_py_wrapper_class_for_id!(
    OrganizationID,
    libparsec_types::OrganizationID,
    __repr__,
    __copy__,
    __deepcopy__,
    __str__,
    __richcmp__ ord,
    __hash__,
);

#[pymethods]
impl OrganizationID {
    #[new]
    fn new(organization_id: Bound<'_, PyAny>) -> PyResult<Self> {
        if let Ok(organization_id) = organization_id.extract::<Self>() {
            Ok(organization_id)
        } else if let Ok(organization_id) = organization_id.extract::<&str>() {
            match organization_id.parse::<libparsec_types::OrganizationID>() {
                Ok(organization_id) => Ok(Self(organization_id)),
                Err(err) => Err(PyValueError::new_err(err.to_string())),
            }
        } else {
            // NOTE: We return `ValueError` instead of `TypeError` to be able to use it with
            // pydantic `PlainValidator`
            Err(PyValueError::new_err(format!(
                "Does not support converting {} to OrganizationID",
                organization_id.get_type().name()?.to_str()?
            )))
        }
    }

    #[getter]
    fn str(&self) -> &str {
        self.0.as_ref()
    }

    #[classmethod]
    #[pyo3(name = "__get_pydantic_core_schema__")]
    fn get_pydantic_core_schema<'py>(
        cls: &Bound<'py, PyType>,
        _source_type: &Bound<'_, PyType>,
        _handler: &Bound<'_, PyAny>,
        py: Python<'py>,
    ) -> PyResult<Bound<'py, PyAny>> {
        use crate::pydantic_support::{inner::CoreSchemaModule, str_like_validator};
        let core_schema = CoreSchemaModule::new(py)?;

        str_like_validator!(
            core_schema,
            cls,
            // Indicate to pydantic that it just need to call `str(val)` to serialize the value
            ser = core_schema.to_string_ser_schema()?,
            // Use constructor to deserialize the value
            der = cls,
            py
        )
    }
}

crate::pydantic_support::pydantic_json_schema!(
    OrganizationID,
    type = "string",
    description = "The organization name",
    examples = ["MyOrganization"]
);

crate::binding_utils::gen_py_wrapper_class_for_id!(
    UserID,
    libparsec_types::UserID,
    __repr__,
    __copy__,
    __deepcopy__,
    __str__,
    __richcmp__ ord,
    __hash__,
);
gen_uuid!(UserID);

// Helper stuff to be able to use `alice`, `bob` etc. as a user ID in tests
#[cfg(feature = "test-utils")]
#[pymethods]
impl UserID {
    #[getter]
    fn test_nickname(&self) -> Option<&str> {
        self.0.test_nickname()
    }
    #[staticmethod]
    fn test_from_nickname(nickname: &str) -> PyResult<Self> {
        libparsec_types::UserID::test_from_nickname(nickname)
            .map_err(PyValueError::new_err)
            .map(Self)
    }
}

crate::binding_utils::gen_py_wrapper_class_for_id!(
    DeviceLabel,
    libparsec_types::DeviceLabel,
    __repr__,
    __copy__,
    __deepcopy__,
    __str__,
    __richcmp__ ord,
    __hash__,
);

#[pymethods]
impl DeviceLabel {
    #[new]
    fn new(device_label: Bound<'_, PyAny>) -> PyResult<Self> {
        if let Ok(device_label) = device_label.extract::<Self>() {
            Ok(device_label)
        } else if let Ok(device_label) = device_label.extract::<&str>() {
            match device_label.parse::<libparsec_types::DeviceLabel>() {
                Ok(device_label) => Ok(Self(device_label)),
                Err(err) => Err(PyValueError::new_err(err.to_string())),
            }
        } else {
            Err(PyValueError::new_err("Unimplemented"))
        }
    }

    #[staticmethod]
    fn new_redacted(device_id: DeviceID) -> Self {
        Self(libparsec_types::DeviceLabel::new_redacted(device_id.0))
    }

    #[getter]
    fn str(&self) -> &str {
        self.0.as_ref()
    }

    #[classmethod]
    #[pyo3(name = "__get_pydantic_core_schema__")]
    fn get_pydantic_core_schema<'py>(
        cls: &Bound<'py, PyType>,
        _source_type: &Bound<'_, PyType>,
        _handler: &Bound<'py, PyAny>,
        py: Python<'py>,
    ) -> PyResult<Bound<'py, PyAny>> {
        use crate::pydantic_support::{inner::CoreSchemaModule, str_like_validator};
        let core_schema = CoreSchemaModule::new(py)?;

        str_like_validator!(
            core_schema,
            cls,
            // Indicate to pydantic that it just need to call `str(val)` to serialize the value
            ser = core_schema.to_string_ser_schema()?,
            // Use constructor to deserialize the value
            der = cls,
            py
        )
    }
}

crate::pydantic_support::pydantic_json_schema!(
    DeviceLabel,
    type = "string",
    description = "The label of a device",
    examples = ["Alice Device"]
);

crate::binding_utils::gen_py_wrapper_class_for_id!(
    DeviceID,
    libparsec_types::DeviceID,
    __repr__,
    __copy__,
    __deepcopy__,
    __str__,
    __richcmp__ ord,
    __hash__,
);
gen_uuid!(DeviceID);

// Helper stuff to be able to use `alice@dev1`, `bob@dev2` etc. as a device ID in tests
#[cfg(feature = "test-utils")]
#[pymethods]
impl DeviceID {
    #[getter]
    fn test_nickname(&self) -> Option<&str> {
        self.0.test_nickname()
    }
    #[staticmethod]
    fn test_from_nickname(nickname: &str) -> PyResult<Self> {
        libparsec_types::DeviceID::test_from_nickname(nickname)
            .map_err(PyValueError::new_err)
            .map(Self)
    }
}

crate::binding_utils::gen_py_wrapper_class_for_id!(
    HumanHandle,
    libparsec_types::HumanHandle,
    __repr__,
    __copy__,
    __deepcopy__,
    __str__,
    __richcmp__ ord,
    __hash__,
);

#[pymethods]
impl HumanHandle {
    #[new]
    pub fn new(email: EmailAddress, label: &str) -> PyResult<Self> {
        match libparsec_types::HumanHandle::new(email.0, label) {
            Ok(human_handle) => Ok(Self(human_handle)),
            Err(err) => Err(PyValueError::new_err(err.to_string())),
        }
    }

    #[staticmethod]
    fn new_redacted(user_id: UserID) -> Self {
        Self(libparsec_types::HumanHandle::new_redacted(user_id.0))
    }

    #[getter]
    fn str(&self) -> &str {
        self.0.as_ref()
    }

    #[getter]
    fn email(&self) -> EmailAddress {
        EmailAddress(self.0.email().clone())
    }

    #[getter]
    fn label(&self) -> &str {
        self.0.label()
    }
}

crate::binding_utils::gen_py_wrapper_class_for_id!(
    EmailAddress,
    libparsec_types::EmailAddress,
    __repr__,
    __copy__,
    __deepcopy__,
    __str__,
    __richcmp__ ord,
    __hash__,
);

#[pymethods]
impl EmailAddress {
    #[new]
    pub fn new(raw: &str) -> PyResult<Self> {
        libparsec_types::EmailAddress::from_str(raw)
            .map(Self)
            .map_err(|e| PyValueError::new_err(e.to_string()))
    }

    #[getter]
    fn str(&self) -> String {
        self.0.to_string()
    }

    #[classmethod]
    #[pyo3(name = "__get_pydantic_core_schema__")]
    fn get_pydantic_core_schema<'py>(
        cls: &Bound<'py, PyType>,
        _source_type: &Bound<'_, PyType>,
        _handler: &Bound<'py, PyAny>,
        py: Python<'py>,
    ) -> PyResult<Bound<'py, PyAny>> {
        use crate::pydantic_support::{inner::CoreSchemaModule, str_like_validator};
        let core_schema = CoreSchemaModule::new(py)?;

        str_like_validator!(
            core_schema,
            cls,
            // Indicate to pydantic that it just need to call `str(val)` to serialize the value
            ser = core_schema.to_string_ser_schema()?,
            // Use constructor to deserialize the value
            der = cls,
            py
        )
    }
}

crate::pydantic_support::pydantic_json_schema!(
    EmailAddress,
    type = "string",
    format = "email",
    description = "An email address",
    examples = ["zack@example.com"]
);

crate::binding_utils::gen_py_wrapper_class_for_id!(
    AccessToken,
    libparsec_types::AccessToken,
    __repr__,
    __copy__,
    __deepcopy__,
    __str__,
    __richcmp__ eq,
    __hash__,
);

#[pymethods]
impl AccessToken {
    #[classmethod]
    fn from_bytes(_cls: ::pyo3::Bound<'_, ::pyo3::types::PyType>, bytes: &[u8]) -> PyResult<Self> {
        libparsec_types::AccessToken::try_from(bytes)
            .map(Self)
            .map_err(|e| ::pyo3::exceptions::PyValueError::new_err(e.to_string()))
    }

    #[classmethod]
    fn from_hex(_cls: ::pyo3::Bound<'_, ::pyo3::types::PyType>, hex: &str) -> PyResult<Self> {
        libparsec_types::AccessToken::from_hex(hex)
            .map(Self)
            .map_err(|e| ::pyo3::exceptions::PyValueError::new_err(e.to_string()))
    }

    #[classmethod]
    #[pyo3(name = "new")]
    fn default(_cls: ::pyo3::Bound<'_, ::pyo3::types::PyType>) -> Self {
        Self(libparsec_types::AccessToken::default())
    }

    #[getter]
    fn bytes(&self) -> &[u8] {
        self.0.as_bytes()
    }

    fn to_hex(&self) -> String {
        self.0.hex()
    }

    #[getter]
    fn hex(&self) -> String {
        self.0.hex()
    }

    #[classmethod]
    #[pyo3(name = "__get_pydantic_core_schema__")]
    fn get_pydantic_core_schema<'py>(
        cls: &Bound<'py, PyType>,
        _source_type: &Bound<'_, PyType>,
        _handler: &Bound<'py, PyAny>,
        py: Python<'py>,
    ) -> PyResult<Bound<'py, PyAny>> {
        use crate::pydantic_support::{
            inner::CoreSchemaModule, str_like_serializer, str_like_validator,
        };
        let core_schema = CoreSchemaModule::new(py)?;

        let ser_schema = str_like_serializer!(core_schema, cls.getattr("to_hex")?, py)?;

        str_like_validator!(
            core_schema,
            cls,
            // Indicate to pydantic that it just need to call `str(val)` to serialize the value
            ser = ser_schema,
            // Use constructor to deserialize the value
            der = cls.getattr("from_hex")?,
            py
        )
    }
}

crate::pydantic_support::pydantic_json_schema!(
    AccessToken,
    type = "string",
    format = "uuid",
    description = "A Token",
    examples = ["4263b5fb763b48e897bbef8228f71a45"]
);
