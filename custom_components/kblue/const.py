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

DEFAULT_TRAVEL_TIME = 30
DEFAULT_FEEDBACK_TIMEOUT = 90
DEFAULT_FTP_PATH = "/resource/cns02.dat"
