"""The master: transport choice, validation, uniqueness and reconfiguration."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Generator, Mapping
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from modbus_connection import (
    ModbusConnectionError,
    ModbusExceptionError,
    ModbusTimeoutError,
    ReadBlock,
)
from modbus_connection.mock import MockModbusUnit
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.mtdx62.config_flow import _async_validate
from custom_components.mtdx62.const import (
    CONF_BAUDRATE,
    CONF_MODEL,
    CONF_PARITY,
    CONF_STOPBITS,
    CONF_TYPE,
    CONF_UNIT_ID,
    DEFAULT_BAUDRATE,
    DOMAIN,
    MODEL_MTD262,
    MODELS,
    TYPE_SERIAL,
    TYPE_TCP,
)
from custom_components.mtdx62.helpers import YAML_HUBS_STORE

VALIDATE = "custom_components.mtdx62.config_flow._async_validate"


@pytest.fixture
def validating() -> Generator[AsyncMock]:
    """Pretend the sensor answered, without touching a bus."""
    with patch(VALIDATE, new_callable=AsyncMock) as validate:
        yield validate


async def test_menu_offers_both_transports(hass: HomeAssistant) -> None:
    """The first step asks how the sensor is reached."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )

    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "user"
    assert result["menu_options"] == ["tcp", "serial"]


async def test_tcp_entry_is_created(
    hass: HomeAssistant,
    validating: AsyncMock,
    entry_data: dict[str, Any],
    tcp_form: dict[str, Any],
) -> None:
    """A reachable sensor produces an entry titled after its model."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "tcp"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "tcp"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], tcp_form)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "MTD062-MB (5.8 GHz)"
    assert result["data"] == entry_data
    assert result["result"].unique_id == "tcp:192.168.1.50:502#1"
    validating.assert_awaited_once()


async def test_serial_entry_is_created(hass: HomeAssistant, validating: AsyncMock) -> None:
    """An untouched form submits the factory link: 9600, no parity, one stop bit."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "serial"}
    )

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "device": "/dev/ttyUSB0",
            CONF_UNIT_ID: 3,
            CONF_MODEL: MODEL_MTD262,
        },
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_TYPE] == TYPE_SERIAL
    assert result["data"][CONF_BAUDRATE] == DEFAULT_BAUDRATE
    assert result["data"][CONF_PARITY] == "N"
    assert result["data"][CONF_STOPBITS] == 1
    assert result["result"].unique_id == "serial:/dev/ttyUSB0:9600:N:1#3"


@pytest.mark.parametrize(
    "stopbits",
    [
        pytest.param("1", id="string-from-the-selector"),
        pytest.param(1, id="number-from-the-frontend"),
    ],
)
async def test_stop_bits_are_accepted_in_either_form(
    hass: HomeAssistant, validating: AsyncMock, stopbits: str | int
) -> None:
    """A browser sends the option as a string, a test or a script may send a number."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "serial"}
    )

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "device": "/dev/ttyUSB0",
            CONF_STOPBITS: stopbits,
            CONF_UNIT_ID: 3,
            CONF_MODEL: MODEL_MTD262,
        },
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_STOPBITS] == 1


async def test_unreachable_sensor_shows_an_error(
    hass: HomeAssistant, tcp_form: dict[str, Any]
) -> None:
    """mtdx62-connection «Молчание»: a silent sensor is not reported as a refusal."""
    with patch(VALIDATE, new_callable=AsyncMock, side_effect=ModbusTimeoutError()):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "tcp"}
        )
        result = await hass.config_entries.flow.async_configure(result["flow_id"], tcp_form)

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}
    assert result["description_placeholders"] == {"link": "192.168.1.50:502"}
    assert not hass.config_entries.async_entries(DOMAIN)


@pytest.mark.parametrize(
    ("error", "register"),
    [
        pytest.param(
            ModbusExceptionError(
                2,
                "illegal data address",
                block=ReadBlock(space="input", address=0x0020, count=1),
            ),
            "0x0020",
            id="block-address",
        ),
        pytest.param(ModbusExceptionError(2, "illegal data address"), "unknown", id="no-block"),
    ],
)
async def test_a_refused_check_names_the_register(
    hass: HomeAssistant,
    tcp_form: dict[str, Any],
    error: Exception,
    register: str,
) -> None:
    """mtdx62-connection «Отказ проверки называется отказом»: a refusal names its register."""
    with patch(VALIDATE, new_callable=AsyncMock, side_effect=error):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "tcp"}
        )
        result = await hass.config_entries.flow.async_configure(result["flow_id"], tcp_form)

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "device_rejected_check"}
    assert result["description_placeholders"] == {
        "link": "192.168.1.50:502",
        "register": register,
    }
    assert not hass.config_entries.async_entries(DOMAIN)


async def test_link_conflict_shows_its_own_error(
    hass: HomeAssistant, tcp_form: dict[str, Any]
) -> None:
    """The modbus integration refuses a second set of link settings; we say so."""
    with patch(
        VALIDATE,
        new_callable=AsyncMock,
        side_effect=HomeAssistantError("different settings"),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "tcp"}
        )
        result = await hass.config_entries.flow.async_configure(result["flow_id"], tcp_form)

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "connection_conflict"}


async def test_a_failed_check_keeps_what_the_user_typed(
    hass: HomeAssistant, tcp_form: dict[str, Any]
) -> None:
    """After a failure the form comes back with the settings, not the defaults."""
    submitted = {**tcp_form, CONF_UNIT_ID: 9}
    with patch(VALIDATE, new_callable=AsyncMock, side_effect=ModbusTimeoutError()):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "tcp"}
        )
        result = await hass.config_entries.flow.async_configure(result["flow_id"], submitted)

    assert result["type"] is FlowResultType.FORM
    suggested = {
        marker.schema: marker.description["suggested_value"]
        for marker in result["data_schema"].schema
        if getattr(marker, "description", None)
    }
    assert suggested[CONF_UNIT_ID] == 9
    assert suggested[CONF_HOST] == submitted[CONF_HOST]


async def test_retry_after_a_refusal_replaces_the_stale_flow(
    hass: HomeAssistant, tcp_form: dict[str, Any]
) -> None:
    """mtdx62-connection «Повтор после отказа»: a retry creates the entry, not a busy flow."""
    with patch(
        VALIDATE,
        new_callable=AsyncMock,
        side_effect=[ModbusExceptionError(2, "illegal data address"), None],
    ):
        first = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        first = await hass.config_entries.flow.async_configure(
            first["flow_id"], {"next_step_id": "tcp"}
        )
        first = await hass.config_entries.flow.async_configure(first["flow_id"], tcp_form)
        assert first["type"] is FlowResultType.FORM
        assert first["errors"] == {"base": "device_rejected_check"}

        retry = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        retry = await hass.config_entries.flow.async_configure(
            retry["flow_id"], {"next_step_id": "tcp"}
        )
        retry = await hass.config_entries.flow.async_configure(retry["flow_id"], tcp_form)

    assert retry["type"] is FlowResultType.CREATE_ENTRY
    assert retry["result"].unique_id == "tcp:192.168.1.50:502#1"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1
    progress = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert first["flow_id"] not in {flow["flow_id"] for flow in progress}


async def test_a_flow_for_another_link_is_not_aborted(
    hass: HomeAssistant, tcp_form: dict[str, Any]
) -> None:
    """mtdx62-connection «Другое устройство»: another port's flow stays in progress."""
    with patch(
        VALIDATE,
        new_callable=AsyncMock,
        side_effect=[ModbusExceptionError(2, "illegal data address"), None],
    ):
        first = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        first = await hass.config_entries.flow.async_configure(
            first["flow_id"], {"next_step_id": "tcp"}
        )
        first = await hass.config_entries.flow.async_configure(
            first["flow_id"], {**tcp_form, CONF_PORT: 503}
        )
        assert first["type"] is FlowResultType.FORM

        second = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        second = await hass.config_entries.flow.async_configure(
            second["flow_id"], {"next_step_id": "tcp"}
        )
        second = await hass.config_entries.flow.async_configure(second["flow_id"], tcp_form)

    assert second["type"] is FlowResultType.CREATE_ENTRY
    progress = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert first["flow_id"] in {flow["flow_id"] for flow in progress}


async def test_a_reconfigure_flow_is_not_aborted_by_an_add(
    hass: HomeAssistant,
    validating: AsyncMock,
    mock_entry: MockConfigEntry,
    tcp_form: dict[str, Any],
) -> None:
    """mtdx62-connection «Устаревший поток не блокирует повтор»: reconfigure is left alone."""
    mock_entry.add_to_hass(hass)
    reconfigure = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": mock_entry.entry_id},
    )
    assert reconfigure["type"] is FlowResultType.FORM

    user = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    user = await hass.config_entries.flow.async_configure(user["flow_id"], {"next_step_id": "tcp"})
    user = await hass.config_entries.flow.async_configure(user["flow_id"], tcp_form)

    assert user["type"] is FlowResultType.ABORT
    assert user["reason"] == "already_configured"
    progress = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert reconfigure["flow_id"] in {flow["flow_id"] for flow in progress}


async def test_a_port_that_cannot_be_opened_says_so(
    hass: HomeAssistant, tcp_form: dict[str, Any]
) -> None:
    """A missing or busy port is a different problem from a silent sensor."""
    with patch(
        VALIDATE,
        new_callable=AsyncMock,
        side_effect=ModbusConnectionError("could not open serial port"),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "tcp"}
        )
        result = await hass.config_entries.flow.async_configure(result["flow_id"], tcp_form)

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_open_link"}


async def test_a_missing_serial_device_says_it_is_missing(
    hass: HomeAssistant, validating: AsyncMock
) -> None:
    """A path that does not exist is not the same as a port that will not open."""
    missing = "/dev/ttyAMA99"
    with patch(
        VALIDATE,
        new_callable=AsyncMock,
        side_effect=ModbusConnectionError(f"could not open serial port {missing}"),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "serial"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                "device": missing,
                CONF_UNIT_ID: 1,
                CONF_MODEL: MODEL_MTD262,
            },
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "port_missing"}
    assert result["description_placeholders"]["link"] == missing


async def test_a_port_open_under_another_name_is_reported(
    hass: HomeAssistant, validating: AsyncMock
) -> None:
    """The same device under two spellings looks free until the open fails."""
    device = "/dev/ttyUSB0"
    with (
        patch(
            VALIDATE,
            new_callable=AsyncMock,
            side_effect=ModbusConnectionError(f"could not open serial port {device}"),
        ),
        patch(
            "custom_components.mtdx62.config_flow.same_device_under_another_path",
            return_value="/dev/serial/by-id/usb-ftdi-1",
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "serial"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"device": device, CONF_UNIT_ID: 1, CONF_MODEL: MODEL_MTD262},
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "port_held_elsewhere"}
    assert result["description_placeholders"]["held"] == "/dev/serial/by-id/usb-ftdi-1"


async def test_a_failed_reconfigure_keeps_what_the_user_typed(
    hass: HomeAssistant,
    validating: AsyncMock,
    mock_entry: MockConfigEntry,
    tcp_form: dict[str, Any],
) -> None:
    """The reconfigure form keeps the edited address, not the stored one."""
    mock_entry.add_to_hass(hass)

    with patch(VALIDATE, new_callable=AsyncMock, side_effect=ModbusTimeoutError()):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={
                "source": config_entries.SOURCE_RECONFIGURE,
                "entry_id": mock_entry.entry_id,
            },
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {**tcp_form, CONF_UNIT_ID: 9}
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}
    suggested = {
        marker.schema: marker.description["suggested_value"]
        for marker in result["data_schema"].schema
        if getattr(marker, "description", None)
    }
    assert suggested[CONF_UNIT_ID] == 9


async def test_a_port_held_by_a_yaml_setup_is_named(
    hass: HomeAssistant, validating: AsyncMock
) -> None:
    """A `modbus:` entry in configuration.yaml keeps its port to itself."""
    hass.data[YAML_HUBS_STORE] = {"default": SimpleNamespace(endpoint=("serial", "/dev/ttyAMA0"))}
    with patch(
        VALIDATE,
        new_callable=AsyncMock,
        side_effect=ModbusConnectionError("could not open serial port /dev/ttyAMA0"),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "serial"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"device": "/dev/ttyAMA0", CONF_UNIT_ID: 1, CONF_MODEL: MODEL_MTD262},
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "port_used_by_yaml_hub"}
    assert result["description_placeholders"]["hub"] == "default"
    assert result["description_placeholders"]["link"] == "/dev/ttyAMA0"


async def test_adding_the_same_sensor_twice_aborts(
    hass: HomeAssistant,
    validating: AsyncMock,
    mock_entry: MockConfigEntry,
    tcp_form: dict[str, Any],
) -> None:
    """One sensor on one link is one entry."""
    mock_entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "tcp"}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], tcp_form)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reconfigure_changes_the_bus_address(
    hass: HomeAssistant,
    validating: AsyncMock,
    mock_entry: MockConfigEntry,
    tcp_form: dict[str, Any],
) -> None:
    """Changing the address keeps the entry and its entities."""
    mock_entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": mock_entry.entry_id},
    )
    assert result["step_id"] == "reconfigure"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**tcp_form, CONF_UNIT_ID: 5}
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert mock_entry.data[CONF_UNIT_ID] == 5
    assert mock_entry.unique_id == "tcp:192.168.1.50:502#5"


async def test_validation_reads_through_a_unit_nobody_holds(
    hass: HomeAssistant, tcp_form: dict[str, Any], seed_readings: MockModbusUnit
) -> None:
    """The setup check runs on a temporary unit, not on a stored entry."""
    seen: dict[str, Any] = {}

    @asynccontextmanager
    async def temporary_unit(
        hass: HomeAssistant, params: Mapping[str, Any], unit_id: int
    ) -> AsyncIterator[MockModbusUnit]:
        seen["unit_id"] = unit_id
        yield seed_readings

    with patch("custom_components.mtdx62.config_flow.async_get_temporary_unit", temporary_unit):
        await _async_validate(hass, {CONF_TYPE: TYPE_TCP, **tcp_form, CONF_UNIT_ID: 7})

    assert seen["unit_id"] == 7


async def test_reconfigure_refuses_a_sensor_another_entry_already_has(
    hass: HomeAssistant,
    validating: AsyncMock,
    mock_entry: MockConfigEntry,
    tcp_form: dict[str, Any],
) -> None:
    """Two entries must not end up describing the same device on the bus."""
    mock_entry.add_to_hass(hass)
    MockConfigEntry(
        domain=DOMAIN,
        title="MTD262-MB (24 GHz)",
        data={**tcp_form, CONF_UNIT_ID: 2},
        unique_id="tcp:192.168.1.50:502#2",
    ).add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": mock_entry.entry_id},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**tcp_form, CONF_UNIT_ID: 2}
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert mock_entry.data[CONF_UNIT_ID] == 1


MODEL_LABEL_FILES = ("strings.json", "translations/en.json", "translations/ru.json")


@pytest.mark.parametrize("name", MODEL_LABEL_FILES)
def test_every_model_has_a_label(name: str) -> None:
    """A model without a label shows its key in the dropdown."""
    source = Path(__file__).resolve().parent.parent / "custom_components" / "mtdx62" / name
    payload = json.loads(source.read_text(encoding="utf-8"))
    labels = payload.get("selector", {}).get("model", {}).get("options", {})
    assert set(labels) == set(MODELS), f"{name}: model labels do not match the models"
    assert all(labels.values()), f"{name}: an empty model label"
