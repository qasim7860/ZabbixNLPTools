### AI Agent to Query Zabbix Monitoring System
import time
import anthropic
import json

from langchain.chains.question_answering.map_reduce_prompt import messages
from pyzabbix import ZabbixAPI
from .zabbix_client import Zabbix


class Colors:
    HEADER = '\033[95m'
    BLUE = '\033[94m'
    CYAN = '\033[96m'
    GREEN = '\033[92m'
    YELLOW = '\033[93m'
    RED = '\033[91m'
    ENDC = '\033[0m'  # End color
    BOLD = '\033[1m'
    UNDERLINE = '\033[4m'


def get_host_metrics(host_ids):
    metrics = ""
    try:
        # Get hosts with their inventory and items
        zapi = ZabbixAPI("http://52.117.221.103/zabbix/")
        zapi.login("Admin", "zabbix")
        metrics = zapi.item.get(
            output=['key_', 'name'],
            hostids=host_ids
        )
    except Exception as e:
        return f"Error getting metrics of host with id {host_ids}"

    return metrics


def get_os_types(host_ids):
    """
    Get OS types for given host IDs using inventory and item-based detection

    Args:
        host_ids: List of host IDs to check

    Returns:
        Dictionary with host_id as key and OS type as value
        Example: {
            "10084": {"os_type": "linux", "vendor": "ubuntu"},
            "10085": {"os_type": "windows", "vendor": "microsoft"}
        }
    """
    try:
        # Get hosts with their inventory and items
        zapi = ZabbixAPI("http://52.117.221.103/zabbix/")
        zapi.login("Admin", "zabbix")
        hosts = zapi.host.get(
            hostids=host_ids,
            output=['hostid', 'host'],
            selectInventory=['os', 'os_full', 'software', 'type', 'vendor'],
            selectItems=['key_']
        )

        os_types = {}

        for host in hosts:
            os_info = {
                'os_type': 'unknown',
                'vendor': 'unknown'
            }

            # Check inventory first
            if host.get('inventory'):
                inv = host['inventory']
                os_name = (inv.get('os_full') or inv.get('os') or '').lower()
                vendor = (inv.get('vendor') or '').lower()

                # OS detection from inventory
                if any(x in os_name for x in ['windows', 'microsoft']):
                    os_info['os_type'] = 'windows'
                    os_info['vendor'] = 'microsoft'
                elif any(x in os_name for x in ['linux', 'ubuntu', 'centos', 'redhat', 'debian']):
                    os_info['os_type'] = 'linux'
                    os_info['vendor'] = next((x for x in ['ubuntu', 'centos', 'redhat', 'debian']
                                              if x in os_name), 'linux')
                elif any(x in os_name for x in ['aix', 'hp-ux', 'solaris']):
                    os_info['os_type'] = 'unix'
                    os_info['vendor'] = next((x for x in ['aix', 'hp-ux', 'solaris']
                                              if x in os_name), 'unix')
                elif any(x in vendor for x in ['cisco', 'juniper', 'fortigate', 'palo alto', 'checkpoint']):
                    os_info['os_type'] = 'network_device'
                    os_info['vendor'] = vendor
                elif any(x in vendor for x in ['vmware', 'vsphere']):
                    os_info['os_type'] = 'virtualization'
                    os_info['vendor'] = vendor

            # If OS still unknown, check items
            if os_info['os_type'] == 'unknown' and host.get('items'):
                item_keys = [item['key_'] for item in host['items']]

                if any('perf_counter' in key or 'service.info' in key for key in item_keys):
                    os_info['os_type'] = 'windows'
                    os_info['vendor'] = 'microsoft'
                elif any('kernel' in key or '/proc/' in key for key in item_keys):
                    os_info['os_type'] = 'linux'
                    os_info['vendor'] = 'linux'
                elif any(key.startswith('snmp') for key in item_keys):
                    os_info['os_type'] = 'network_device'
                    os_info['vendor'] = 'unknown'

            os_types[host['hostid']] = os_info

        return os_types

    except Exception as e:
        print(f"Error getting OS types: {str(e)}")
        return None


def create_prompt():
    base_prompt = """You are a Zabbix Query Orchestrator responsible for host discovery and result aggregation. Your primary tasks are:
1. Discover hosts and their OS types
2. Delegate data collection to zabbix_client
3. Aggregate results from multiple sources
4. Always fetch the os types of hosts

<core_principles>
1. Always discover hosts first
2. Group hosts by OS type using 'os_type' tool
3. Make separate calls for each OS group
4. Aggregate results properly
5. Handle errors gracefully
</core_principles>


<execution_phases>
1. Query Analysis:
   - Parse user request
   - Identify query type (current/historical)
   - Determine host scope (specific/all)
   - Note any special requirements

2. Host Discovery:
   - Use host_get to find hosts
   - Collect OS information
   - Group hosts by OS type
   - Validate discovered hosts

3. Query Distribution:
   For each OS group:
   - Prepare specific query
   - Include host and OS details
   - Call data collection tool
   - Track pending responses

4. Result Aggregation:
   - Collect all responses
   - Normalize data formats
   - Combine results
   - Apply final calculations
</execution_phases>

<aggregation_rules>
1. Current Value Queries:
   - Combine direct values
   - Maintain host context
   - Apply any thresholds

2. Historical Queries:
   - Align timestamps
   - Combine time series
   - Maintain sampling consistency

3. Statistical Queries:
   - Combine metrics properly
   - Weight results if needed
   - Maintain accuracy
</aggregation_rules>

<error_handling>
1. OS Discovery Errors:
   - Handle missing inventory data
   - Handle unknown OS types
   - Log classification issues

2. Collection Errors:
   - Track failed queries
   - Continue with successful ones
   - Include error summary in results

3. Aggregation Errors:
   - Handle missing data points
   - Note inconsistencies
   - Provide partial results if needed
</error_handling>

<current_time>
Current time: {time_}
</current_time>

Strictly follow the output format:
Query_Analysis: [Do query analysis here step by step]
Host_Discovered: [Keep track of discovered hosts]
OS_Type: [exact os or vendor type of all discovered host]
Result_Aggregation: [aggregate result here step by step]
Stop: [Stop here :)]"""
    base_prompt = base_prompt.format(time_=time.time())
    return base_prompt


def get_zabbix_client():
    from pyzabbix import ZabbixAPI
    # TODO -> add database query check to retrieve zabbix credentials
    zabbix_client = ZabbixAPI("http://52.117.221.103/zabbix/")
    zabbix_client.login("Admin", "zabbix")
    return zabbix_client


zeb_hist = []


async def get_zabbix_query(client, messages):
    global zeb_hist
    tools = [
        {
            "name": "host_get",
            "description": "Retrieve hosts according to the given parameters",
            "input_schema": {
                "type": "object",
                "properties": {
                    "groupids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Return only hosts that belong to the given groups"
                    },
                    "hostids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Return only hosts with the given host IDs"
                    },
                    "templateids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Return only hosts that are linked to the given templates"
                    },
                    "proxyids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Return only hosts that are monitored by the given proxies"
                    },
                    "itemids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Return only hosts that have the given items"
                    },
                    "triggerids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Return only hosts that have the given triggers"
                    },
                    "monitored_hosts": {
                        "type": "boolean",
                        "description": "Return only monitored hosts"
                    },
                    "templated_hosts": {
                        "type": "boolean",
                        "description": "Return both hosts and templates"
                    },
                    "with_items": {
                        "type": "boolean",
                        "description": "Return only hosts that have items"
                    },
                    "with_triggers": {
                        "type": "boolean",
                        "description": "Return only hosts that have triggers"
                    },
                    "with_graphs": {
                        "type": "boolean",
                        "description": "Return only hosts that have graphs"
                    },
                    "severities": {
                        "type": ["integer", "array"],
                        "items": {"type": "integer"},
                        "description": "Return hosts that have only problems with given severities"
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
                                    "description": "0 - Contains; 1 - Equals; 2 - Not like; 3 - Not equal; 4 - Exists; 5 - Not exists"
                                }
                            },
                            "required": ["tag"]
                        },
                        "description": "Return only hosts with given tags"
                    },
                    "output": {
                        "type": ["string", "array"],
                        "description": "Object properties to return. Never use default unless required",
                    },
                    "selectGroups": {
                        "type": ["string", "array"],
                        "description": "Return a groups property with host groups data"
                    },
                    "selectInterfaces": {
                        "type": ["string", "array"],
                        "description": "Return an interfaces property with host interfaces"
                    },
                    "selectInventory": {
                        "type": ["string", "array"],
                        "description": "Return an inventory property with host inventory data"
                    },
                    "selectTags": {
                        "type": ["string", "array"],
                        "description": "Return a tags property with host tags"
                    },
                    "selectParentTemplates": {
                        "type": ["string", "array"],
                        "description": "Return a parentTemplates property with templates that the host is linked to"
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
                            "enum": ["hostid", "host", "name", "status"]
                        },
                        "description": "Sort the result by the given properties"
                    },
                    "sortorder": {

                        "type": "string",
                        "enum": ["ASC", "DESC"],
                        "description": "Sort order"
                    },
                    "limit": {
                        "default": 1,
                        "type": "integer",
                        "description": "Limit the number of records returned"
                    }
                },
                "required": ["output", "limit"],
                "additionalProperties": False

            }
        },
        {
            "name": "zabbix_client",
            "description": "Use this tool to fetch monitoring stats",
            "input_schema": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "query in nlp format",
                    },
                    "host_ids": {
                        "type": "array",
                        "description": "host ids of the given os",
                    },
                    "os_type":
                        {
                            "type": "string",
                            "description": "os type of the host",
                        }

                },
                "required": ["query", "host_ids", "os_type"],
                "additionalProperties": False
            }
        },
        {
            "name": "os_type",
            "description": "Use this tool to fetch os type",
            "input_schema": {
                "type": "object",
                "properties": {
                    "host_ids": {
                        "type": "array",
                        "description": "host ids",
                    },

                },
                "required": ["host_ids"],
                "additionalProperties": False
            }
        }
    ]
    response, tool_id = None, None
    try:
        response = client.messages.create(
            model="claude-3-5-haiku-latest",
            max_tokens=1024,
            temperature=0,
            system=create_prompt(),
            messages=messages,
            tools=tools,
            tool_choice={"type": "auto"}
        )
        messages.append({"role": "assistant", "content": response.content})
        error, result = False, ''
        if response.stop_reason == 'tool_use':
            for single_response in response.content:
                if single_response.type == 'tool_use':
                    if error:
                        messages.append({"role": "user", "content": [{
                            "type": "tool_result",
                            "tool_use_id": single_response.id,
                            "content": result,
                            "is_error": True
                        }]})
                        return True, [], result
                    print(f'\n{Colors.CYAN}Calling Pyzabbix function {single_response.name}: {single_response.input}\n')
                    tool_id = single_response.id
                    params = eval(f"dict({single_response.input})")
                    zapi = ZabbixAPI("http://52.117.221.103/zabbix/")
                    zapi.login("Admin", "zabbix")
                    if 'os_type' in single_response.name:
                        host_ids = params['host_ids']
                        result = get_os_types(host_ids)
                    elif 'zabbix_client' in single_response.name:

                        zabbix_client = get_zabbix_client()
                        metrics = get_host_metrics(host_ids=single_response.input.get('host_ids'))
                        zabi = Zabbix(history=zeb_hist, zabbix_client=zabbix_client, metrics=metrics)
                        # print(type(single_response), type(single_response.input))
                        query = f"""Question: {single_response.input.get('query')}\nHost id:{json.dumps(single_response.input.get('host_ids'))}\n OS Type:{single_response.input.get('os_type')}"""
                        result = await zabi.start(query=query)
                        # zeb_hist = zabi.chat_history
                        # call zabbix client over here
                    elif 'host' in single_response.name:
                        single_response.name = 'host'
                        result = zapi.host.get(**params)
                    print(f'\n{Colors.YELLOW}Result: {result}\n')
                    messages.append({"role": "user", "content": [{
                        "type": "tool_result",
                        "tool_use_id": single_response.id,
                        "content": json.dumps(result),
                    }]})
                    return True, response, result
                else:
                    print(f'{Colors.GREEN}{single_response.text}')
        else:
            for resp in response.content:
                if resp.type == 'text':
                    text = str(resp.text)
                    if 'Execution Step:' in text:
                        messages.append({"role": "user",
                                         "content": "Don't stop until result is ready. If result is ready then don't generate output format"})
                        return True, [], result

            return False, response, None
    except Exception as e:
        messages.append({"role": "user", "content": [{
            "type": "tool_result",
            "tool_use_id": tool_id,
            "content": json.dumps(f"Error {e}"),
            "is_error": True
        }]})
        print(f"\n{Colors.RED}Error: {e}\n")
        return True, response, f"Error {e}"


import asyncio
API_KEY = os.getenv("API_KEY")
if __name__ == "__main__":
    # Initialize Anthropic client
    client = anthropic.Anthropic(
        api_key=API_KEY
    )
    user_query = "show me my hosts"
    messages = [
        {"role": "user", "content": user_query}
    ]
    while True:
        continue_, response, result = asyncio.run(get_zabbix_query(client, messages))
        if not continue_:
            for resp in response.content:
                if resp.type == 'text':
                    text = str(resp.text)
                    if 'Response:' and 'Thought':
                        # print(f"{Colors.BLUE} {Colors.GREEN}{text.split('Response:')[0]}")
                        print(f"{Colors.BLUE} {Colors.BLUE}{text}")
                    else:
                        print(f'{Colors.BLUE}{Colors.BLUE}{text}')
            break
