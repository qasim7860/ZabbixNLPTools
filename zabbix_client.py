import contextlib
import json
import time
from io import StringIO

from anthropic import APIConnectionError, RateLimitError, APIStatusError
from loguru import logger

from app.whisper.consts import WHISPER_USER_ROLE, WHISPER_ASSISTANT_ROLE
from app.whisper.llms.anthropic import AnthropicLLM
from .prompt import SYSTEM


class Zabbix:
    def __init__(self, history, zabbix_client, metrics=None):
        self.base_llm = AnthropicLLM()
        self.base_llm.messages = history
        self.chat_history = history
        self.zabbix_client = zabbix_client
        self.tools = self.get_tools()
        self.metrics = metrics

    def create_prompt(self):
        base_prompt = SYSTEM.format(time_=time.time(), metrics=self.metrics)
        return base_prompt

    def get_tools(self):
        tools = [
            {
                "name": "history_get",
                "description": "Retrieve history data from Zabbix according to specified parameters",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "history": {
                            "type": "integer",
                            "description": "History object types to return. Possible values:\n0 - numeric float;\n1 - character;\n2 - log;\n3 - numeric unsigned;\n4 - text;\n5 - binary.",
                            "enum": [0, 1, 2, 3, 4, 5],
                            "default": 3
                        },
                        "hostids": {
                            "type": "array",
                            "items": {
                                "type": "string"
                            },
                            "description": "Return only history from the given host ids."
                        },
                        "itemids": {
                            "type": "array",
                            "items": {
                                "type": "string"
                            },
                            "description": "Return only history from the given item ids."
                        },
                        "time_from": {
                            "type": "integer",
                            "description": "Return only values that have been received after or at the given time. (Unix timestamp)"
                        },
                        "time_till": {
                            "type": "integer",
                            "description": "Return only values that have been received before or at the given time. (Unix timestamp)"
                        },
                        "sortfield": {
                            "type": "array",
                            "items": {
                                "type": "string",
                                "enum": ["itemid", "clock", "ns"]
                            },
                            "description": "Sort the result by the given properties."
                        },
                        "countOutput": {
                            "type": "boolean",
                            "description": "Return the number of records in the result instead of the actual data."
                        },
                        "output": {
                            "type": ["string", "array"],
                            "description": "Object properties to return",
                        },
                        "limit": {
                            "type": "integer",
                            "description": "Limit the number of records returned."
                        },
                        "sortorder": {

                            "type": "string",
                            "enum": ["ASC", "DESC"],
                            "description": "Sort order"
                        },
                        "filter": {
                            "type": "object",
                            "description": "Return only those results that exactly match the given filter."
                        },
                        "search": {
                            "type": "object",
                            "description": """Return results that match the given pattern (case-insensitive).
                                                    Supported fields:
                                                    - key_: Search in item keys
                                                    - name: Search in names
                                                    - description: Search in descriptions
                                                    - host: Search in host names

                                                    Search behavior:
                                                    1. Case-insensitive partial matching
                                                    2. Accepts only string values (not arrays)
                                                    3. Matches anywhere in the string
                                                    4. Can be combined with other parameters

                                                    Examples:
                                                    1. Find CPU-related items:
                                                       {"key_": "cpu"}  # Matches "system.cpu.load", "cpu.util", etc.

                                                    2. Find filesystem items:
                                                       {"key_": "fs.size"}  # Matches "vfs.fs.size", "fs.size.free", etc.

                                                    3. Find by name:
                                                       {"name": "memory"}  # Matches "Free memory", "Memory utilization", etc."""
                        },
                        "searchByAny": {
                            "type": "boolean",
                            "description": "If set to true, return results that match any of the criteria given in the filter or search parameter instead of all of them."
                        },
                        "startSearch": {
                            "type": "boolean",
                            "description": "The search criterion given in search parameter will be compared to the beginning of fields."
                        },
                        "excludeSearch": {
                            "type": "boolean",
                            "description": "Return results that do not match the criteria given in the search parameter."
                        },
                        "searchWildcardsEnabled": {
                            "type": "boolean",
                            "description": "If set to true, allows using \"*\" as a wildcard character in the search parameter."
                        }
                    },
                    "required": ["output", "limit"],
                    "additionalProperties": False
                }
            },
            {
                "name": "item_get",
                "description": "Retrieve items according to the given parameters",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "itemids": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Return only items with the given IDs"
                        },
                        "groupids": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Return only items that belong to the hosts from the given groups"
                        },
                        "hostids": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Return only items that belong to the a single host"
                        },
                        "templateids": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Return only items that belong to the given templates"
                        },
                        "interfaceids": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Return only items that use the given host interfaces"
                        },
                        "triggerids": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Return only items that are used in the given triggers"
                        },
                        "webitems": {
                            "type": "boolean",
                            "description": "Include web items in the result"
                        },
                        "inherited": {
                            "type": "boolean",
                            "description": "Return only items inherited from a template"
                        },
                        "templated": {
                            "type": "boolean",
                            "description": "Return only items that belong to templates"
                        },
                        "monitored": {
                            "type": "boolean",
                            "description": "Return only enabled items that belong to monitored hosts"
                        },
                        "group": {
                            "type": "string",
                            "description": "Return only items that belong to a group with the given name"
                        },
                        "host": {
                            "type": "string",
                            "description": "Return only items that belong to a host with the given name"
                        },
                        "with_triggers": {
                            "type": "boolean",
                            "description": "Return only items that are used in triggers"
                        },
                        "tags": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "tag": {"type": "string"},
                                    "value": {"type": "string"},
                                    "operator": {
                                        "type": "integer",
                                        "enum": [0, 1, 2, 3, 4, 5],
                                        "description": "0 - Like; 1 - Equal; 2 - Not like; 3 - Not equal; 4 - Exists; 5 - Not exists"
                                    }
                                },
                                "required": ["tag"]
                            },
                            "description": "Return only items with given tags"
                        },
                        "output": {
                            "type": ["string", "array"],
                            "items": {
                                "type": "string",
                                "enum": [
                                    "itemid", "name", "key_", "hostid", "delay", "history",
                                    "trends", "status", "value_type", "trapper_hosts", "units",
                                    "logtimefmt", "templateid", "valuemapid", "params", "description"
                                ]
                            },
                            "description": "Object properties to return. Must always include 'hostid'",
                        },
                        "selectHosts": {
                            "type": ["string", "array"],
                            "description": "Return a hosts property with host data that the item belongs to"
                        },
                        "selectInterfaces": {
                            "type": ["string", "array"],
                            "description": "Return an interfaces property with host interfaces used by the item"
                        },
                        "selectTriggers": {
                            "type": ["string", "array"],
                            "description": "Return a triggers property with triggers that the item is used in"
                        },
                        "selectGraphs": {
                            "type": ["string", "array"],
                            "description": "Return a graphs property with graphs that contain the item"
                        },
                        "selectPreprocessing": {
                            "type": ["string", "array"],
                            "description": "Return a preprocessing property with item preprocessing options"
                        },
                        "selectTags": {
                            "type": ["string", "array"],
                            "description": "Return the item tags in tags property"
                        },
                        "filter": {
                            "type": "object",
                            "description": "Return only those results that exactly match the given filter"
                        },
                        "search": {
                            "type": "object",
                            "description": """Return results that match the given pattern (case-insensitive).
                                                    Supported fields:
                                                    - key_: Search in item keys
                                                    - name: Search in names
                                                    - description: Search in descriptions
                                                    - host: Search in host names

                                                    Search behavior:
                                                    1. Case-insensitive partial matching
                                                    2. Accepts only string values (not arrays)
                                                    3. Matches anywhere in the string
                                                    4. Can be combined with other parameters

                                                    Examples:
                                                    1. Find CPU-related items:
                                                       {"key_": "cpu"}  # Matches "system.cpu.load", "cpu.util", etc.

                                                    2. Find filesystem items:
                                                       {"key_": "fs.size"}  # Matches "vfs.fs.size", "fs.size.free", etc.

                                                    3. Find by name:
                                                       {"name": "memory"}  # Matches "Free memory", "Memory utilization", etc."""
                        },
                        "sortfield": {
                            "type": ["string", "array"],
                            "items": {
                                "type": "string",
                                "enum": ["itemid", "name", "key_", "delay", "history", "trends", "type", "status"]
                            },
                            "description": "Sort the result by the given properties"
                        },
                        "sortorder": {

                            "type": "string",
                            "enum": ["ASC", "DESC"],
                            "description": "Sort order"
                        },
                        "limit": {
                            "type": "integer",
                            "description": "Limit the number of records returned"
                        }
                    },
                    "required": ["output"],
                    "additionalProperties": False
                },
            },
            {
                "name": "trend_get",
                "description": "Retrieve trend data according to the given parameters",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "itemids": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Return only trends with the given item IDs"
                        },
                        "time_from": {
                            "type": "integer",
                            "description": "Return only values that have been collected after or at the given time. (Unix timestamp)"
                        },
                        "time_till": {
                            "type": "integer",
                            "description": "Return only values that have been collected before or at the given time. (Unix timestamp)"
                        },
                        "countOutput": {
                            "type": "boolean",
                            "description": "Count the number of retrieved objects"
                        },
                        "limit": {
                            "type": "integer",
                            "description": "Limit the amount of retrieved objects"
                        },
                        "output": {
                            "type": ["string", "array"],
                            "items": {
                                "type": "string",
                                "enum": [
                                    "itemid",
                                    "clock",
                                    "num",
                                    "value_min",
                                    "value_avg",
                                    "value_max"
                                ]
                            },
                            "description": "Set Trend object properties to be returned",
                        }
                    },
                    "required": ["output"],
                    "additionalProperties": False
                },

            },
            {
                "name": "py_run",
                "description": "Run python script",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "script": {
                            "type": "string",
                            "description": "End to end script comes here with python in-built libraries"
                        },
                    },
                    "required": ["script"],
                    "additionalProperties": False
                },

            },
        ]
        return tools

    async def start(self, query: str):
        print("starting client ----->\n\n")
        response = self.get_response_from_llm(query)
        content = await self.process_response(response)

        return content

    async def process_response(self, response):
        if not response:
            raise Exception("Invalid response from llm")
        logger.info(response)

        response_content = response['content']
        try:
            if response['stop_reason'] == 'tool_use':
                for single_response in response_content:
                    if single_response['type'] != 'tool_use':
                        continue

                    self.process_assistant_query(response_content)
                    logger.info(single_response)
                    logger.info(type(single_response))
                    function_args, function_name = single_response['input'], single_response['name']
                    logger.info("-" * 100)
                    logger.info(f"TOOL NAME ----->{function_name}")
                    logger.info(f"function ARGS: {function_args}")
                    logger.info("-" * 100)
                    try:
                        logger.info(f"TOOL -> {function_name}\nPARAMS -> {function_args}")
                        if 'history' in function_name:
                            result = self.zabbix_client.history.get(**function_args)
                        elif 'item' in function_name:
                            result = self.zabbix_client.item.get(**function_args)
                        elif 'py_run' in single_response.name:
                            output_buffer = StringIO()
                            with contextlib.redirect_stdout(output_buffer):
                                exec(single_response.input['script'])
                            # Get the captured output
                            result = output_buffer.getvalue()
                        elif 'trend' in function_name:
                            result = self.zabbix_client.trend.get(**function_args)
                        logger.info(f"RESULT -> {result}")
                        self.process_tool_result(
                            tool_id=single_response['id'],
                            content=json.dumps(result))
                    except Exception as e:
                        logger.info(f"RESULT -> {json.dumps(e)}")
                        self.process_tool_result(
                            tool_id=single_response['id'],
                            content=json.dumps(e))

                # Fetching new response after handling tool call
                new_response = self.get_response_from_llm()
                return await self.process_response(new_response)

            elif response_content:
                for single_response in response_content:
                    if single_response['type'] != 'text':
                        logger.info("Processing user control response")
                        self.process_assistant_query(response_content)
                        user_message = response_content[0]['text']
                        return user_message

            # else:
            #     raise Exception(f"Unexpected response format {response}")

        except Exception as e:
            error = f"Unexpected response format {e}"
            logger.info(error)
            return error

    def process_user_query(self, query):
        self.base_llm.add_message(role=WHISPER_USER_ROLE, content=query)

    def process_assistant_query(self, query):
        self.base_llm.add_message(role=WHISPER_ASSISTANT_ROLE, content=query)

    def process_tool_result(self, tool_id, content, is_error=False):
        content = [{
            "type": "tool_result",
            "tool_use_id": tool_id,
            "content": content,
            "is_error": is_error
        }]
        self.base_llm.add_message(role=WHISPER_USER_ROLE, content=content)

    def get_response_from_llm(self, query=''):
        if query:
            logger.info(f"ADDING USER QUERY -> role='user', content={query}")
            self.process_user_query(query=query)

        try:
            system = [

                {
                    "type": "text",
                    "text": SYSTEM.format(time_=time.time(), metrics=self.metrics)
                }

            ]
            chat_response = self.base_llm.process(tools=self.tools, system=system)
            logger.info(chat_response)
            if not chat_response:
                logger.info("Received empty chat response")
            return chat_response
        except APIConnectionError as e:
            logger.info(f"API connection error: {e}")
            raise
        except RateLimitError as e:
            logger.info(f"Rate limit error: {e}")
        except APIStatusError as e:
            logger.info(f"API status error: {e}")
            logger.info(f"Status code: {e.status_code}, Response: {e.response}")
