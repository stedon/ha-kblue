"""Costanti dell'integrazione Kblue."""

DOMAIN = "kblue"

CONF_PROJECT = "project"
CONF_SOURCE = "source"
CONF_FTP_HOST = "host"
CONF_FTP_USER = "username"
CONF_FTP_PASSWORD = "password"
CONF_FTP_PATH = "path"

OPT_OBJECTS = "objects"  # {ixo: {"name": str, "platform": str, "travel_time": int}}
OPT_TRAVEL_TIME = "travel_time"
OPT_UDP_PORT = "udp_port"
OPT_FEEDBACK_TIMEOUT = "feedback_timeout"
OPT_PRETTY_NAMES = "pretty_names"
OPT_GRID_INVERT = "grid_invert"
OPT_REFRESH_INTERVAL = "refresh_interval"
OPT_FULL_SYNC_INTERVAL = "full_sync_interval"

DEFAULT_TRAVEL_TIME = 30
DEFAULT_FEEDBACK_TIMEOUT = 90
DEFAULT_REFRESH_INTERVAL = 60  # s, 0 = disattivato
DEFAULT_FULL_SYNC_INTERVAL = 900  # s, 0 = disattivato
DEFAULT_FTP_PATH = "/resource/cns02.dat"

# Luce dimmerabile con driver "a pulsante" (opzioni per oggetto)
OBJ_DIMMER_TAP = "dimmer_tap"
OBJ_DIMMER_DECIDE = "dimmer_decide"
OBJ_DIMMER_RAMP = "dimmer_ramp"
OBJ_DIMMER_DURATION_VAR = "dimmer_duration_var"
