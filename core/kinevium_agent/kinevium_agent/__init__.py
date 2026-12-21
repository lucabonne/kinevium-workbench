"""KINEVIUM remote agent.

Runs on robots and other machines; talks to the core only over mutual TLS WebSocket
after SSH-style pairing (design §9.4). Never uses ROS topics for control or metadata.
"""

__version__ = "0.0.0"
