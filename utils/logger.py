'''
PeerNet logging
===============
Configure application logging.

Features:
- Console and file logging
- Colored output (when available)
- Log rotation and directory management
- Module-specific loggers via get_logger()

Usage:
    from utils.logger import get_logger
    logger = get_logger(__name__)
    logger.info("Message")
'''

import logging
import sys
from datetime import datetime
from pathlib import Path

def setup_logging(log_level: str = 'INFO', log_file: str = None):
    """
    Set up logging configuration for the application.
    """
    # Create logs directory if it doesn't exist
    if log_file:
        # Validate log file path to prevent path traversal (including sibling-prefix bypasses)
        base_dir = Path.cwd().resolve()
        log_path = Path(log_file).resolve()
        try:
            log_path.relative_to(base_dir)
        except ValueError:
            raise ValueError("Log file path must be within current directory")
        log_dir = log_path.parent
        log_dir.mkdir(parents=True, exist_ok=True)

    # Configure logging
    log_format = '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    date_format = '%Y-%m-%d %H:%M:%S'

    # Set up formatter
    formatter = logging.Formatter(log_format, date_format)

    # Set up console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)

    # Set up rotating file handler if log_file is specified
    handlers = [console_handler]
    if log_file:
        try:
            from logging.handlers import RotatingFileHandler
            file_handler = RotatingFileHandler(
                log_file, maxBytes=5 * 1024 * 1024, backupCount=5, encoding='utf-8'
            )
            file_handler.setFormatter(formatter)
            handlers.append(file_handler)
        except Exception as e:
            print("Warning: Could not create log file handler: %s" % str(e))

    # Configure root logger
    level = getattr(logging, log_level.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        handlers=handlers,
        force=True,
    )

    # Set specific loggers for external libraries to reduce noise
    logging.getLogger('werkzeug').setLevel(logging.WARNING)
    logging.getLogger('httpx').setLevel(logging.WARNING)
    logging.getLogger('pdfminer').setLevel(logging.ERROR)
    logging.getLogger('mongoengine').setLevel(logging.WARNING)

    logger = logging.getLogger(__name__)
    logger.info("Logging initialized with level %s", log_level)

def get_logger(name: str) -> logging.Logger:
    """
    Get a logger instance for a specific module.
    """
    return logging.getLogger(name)
