import os
from ruamel.yaml import YAML  # type: ignore
SPECS_DIR = "specs"
OUTPUT_FILE = "merged_spec.yaml"
TRACK_FILE = "validated_files.txt"
yaml_ru = YAML()
yaml_ru.preserve_quotes = True
yaml_ru.default_flow_style = False
yaml_ru.width = 4096
def load_yaml(file_path):
    try:
        with open(file_path, "r") as f:
            return yaml_ru.load(f) or {}
    except Exception as e:
        print(f"⚠️ Error reading {file_path}: {e}")
        return {}

def save_yaml(data, file_path):
    with open(file_path, "w") as f:
        yaml_ru.dump(data, f)
def validate_spec(spec, file_name):
    errors = []

    allowed_types = {"string", "number", "integer", "boolean", "array", "object", "null"}

    def type_is_allowed(value):
        if isinstance(value, str):
            return value in allowed_types
        if isinstance(value, list):
            return all(isinstance(v, str) and v in allowed_types for v in value)
        return False

    def has_composition(schema_dict):
        return any(k in schema_dict for k in ("oneOf", "anyOf", "allOf", "not"))

    def has_ref(schema_dict):
        return isinstance(schema_dict, dict) and "$ref" in schema_dict

    def ensure_array_items(items_schema, loc):
        if items_schema is None:
            errors.append(f"{file_name}: {loc} missing 'items'")
            return
        if isinstance(items_schema, list):
            for idx, sub in enumerate(items_schema):
                check_schema(sub, f"{loc}[{idx}]")
        else:
            check_schema(items_schema, loc)

    def check_schema(schema_dict, loc):
        if not isinstance(schema_dict, dict):
            errors.append(f"{file_name}: {loc} must be an object schema")
            return
        if has_ref(schema_dict):
            return
        if has_composition(schema_dict):
            for key in ("oneOf", "anyOf", "allOf"):
                if isinstance(schema_dict.get(key), list):
                    for i, sub in enumerate(schema_dict[key]):
                        check_schema(sub, f"{loc}.{key}[{i}]")
        if "properties" in schema_dict:
            t = schema_dict.get("type")
            if t is None:
                errors.append(f"{file_name}: {loc} missing type (expected 'object' when properties present)")
            else:
                if not type_is_allowed(t):
                    errors.append(f"{file_name}: {loc} has invalid type '{t}'")
                elif (t == "object") or (isinstance(t, list) and "object" in t):
                    pass
                else:
                    errors.append(f"{file_name}: {loc} has type '{t}' but defines properties (expected 'object')")
            props = schema_dict.get("properties")
            if isinstance(props, dict):
                for pname, ps in props.items():
                    if not isinstance(ps, dict):
                        errors.append(f"{file_name}: {loc}.properties.{pname} must be an object schema")
                        continue
                    if not has_ref(ps) and "type" not in ps and not has_composition(ps):
                        errors.append(f"{file_name}: {loc}.properties.{pname} missing type or $ref")
                    if "type" in ps and not type_is_allowed(ps["type"]):
                        errors.append(f"{file_name}: {loc}.properties.{pname} has invalid type '{ps['type']}'")
                    if (ps.get("type") == "array") or (isinstance(ps.get("type"), list) and "array" in ps.get("type")):
                        ensure_array_items(ps.get("items"), f"{loc}.properties.{pname}.items")
        if "type" in schema_dict:
            t = schema_dict.get("type")
            if not type_is_allowed(t):
                errors.append(f"{file_name}: {loc} has invalid type '{t}'")
            if (t == "array") or (isinstance(t, list) and "array" in t):
                ensure_array_items(schema_dict.get("items"), f"{loc}.items")
        else:
            if not has_composition(schema_dict) and not has_ref(schema_dict) and "properties" not in schema_dict:
                errors.append(f"{file_name}: {loc} missing type or $ref")

    # paths: operations and their schemas
    paths = spec.get("paths")
    if paths is None:
        # Support files that directly list paths at the root
        direct_paths = {
            key: value
            for key, value in spec.items()
            if isinstance(key, str) and key.startswith("/") and isinstance(value, dict)
        }
        paths = direct_paths if direct_paths else {}
    elif not isinstance(paths, dict):
        errors.append(f"{file_name}: 'paths' must be an object")
        paths = {}
    for path, methods in paths.items():
        for method, details in methods.items():
            if not isinstance(details, dict):
                errors.append(f"{file_name}: {path} ({method}) invalid structure")
                continue
            if "operationId" not in details:
                errors.append(f"{file_name}: {path} ({method}) missing operationId")
            if "responses" not in details:
                errors.append(f"{file_name}: {path} ({method}) missing responses")

            # parameters
            params = details.get("parameters") or []
            if isinstance(params, list):
                for i, p in enumerate(params):
                    if isinstance(p, dict):
                        sch = p.get("schema")
                        if sch is not None:
                            check_schema(sch, f"paths.{path}.{method}.parameters[{i}].schema")
                        content = p.get("content")
                        if isinstance(content, dict):
                            for mime, media in content.items():
                                if isinstance(media, dict) and "schema" in media:
                                    check_schema(media["schema"], f"paths.{path}.{method}.parameters[{i}].content['{mime}'].schema")

            # requestBody
            rb = details.get("requestBody")
            if isinstance(rb, dict):
                content = rb.get("content", {})
                if isinstance(content, dict):
                    for mime, media in content.items():
                        if isinstance(media, dict) and "schema" in media:
                            check_schema(media["schema"], f"paths.{path}.{method}.requestBody.content['{mime}'].schema")

            # responses
            responses = details.get("responses", {})
            if isinstance(responses, dict):
                for status, response in responses.items():
                    if isinstance(response, dict):
                        content = response.get("content", {})
                        if isinstance(content, dict):
                            for mime, media in content.items():
                                if isinstance(media, dict) and "schema" in media:
                                    check_schema(media["schema"], f"paths.{path}.{method}.responses[{status}].content['{mime}'].schema")

    # components.schemas
    components = spec.get("components", {})
    for schema_name, schema in (components.get("schemas", {}) or {}).items():
        if not isinstance(schema, dict):
            errors.append(f"{file_name}: Schema '{schema_name}' invalid")
            continue
        check_schema(schema, f"components.schemas.{schema_name}")

    # components.parameters
    for pname, param in (components.get("parameters", {}) or {}).items():
        if isinstance(param, dict) and "schema" in param:
            check_schema(param["schema"], f"components.parameters.{pname}.schema")

    # components.requestBodies
    for rb_name, rb in (components.get("requestBodies", {}) or {}).items():
        if isinstance(rb, dict):
            content = rb.get("content", {})
            for mime, media in content.items():
                if isinstance(media, dict) and "schema" in media:
                    check_schema(media["schema"], f"components.requestBodies.{rb_name}.content['{mime}'].schema")

    # components.responses
    for resp_name, resp in (components.get("responses", {}) or {}).items():
        if isinstance(resp, dict):
            content = resp.get("content", {})
            for mime, media in content.items():
                if isinstance(media, dict) and "schema" in media:
                    check_schema(media["schema"], f"components.responses.{resp_name}.content['{mime}'].schema")

    return errors

def get_validated_files():
    if not os.path.exists(TRACK_FILE):
        return set()
    with open(TRACK_FILE, "r") as f:
        return set(line.strip() for line in f.readlines())

def update_validated_files(validated_files):
    with open(TRACK_FILE, "w") as f:
        for file in validated_files:
            f.write(file + "\n")
def merge_specs():
    print(f"🔍 Scanning folder: {SPECS_DIR}")

    validated_files = get_validated_files()
    all_errors = []

    seen_paths = set()
    seen_operation_ids = set()
    seen_schemas = set()
    specs_to_merge = []
    merged_spec = {}
    if os.path.exists(OUTPUT_FILE):
        print(f"📂 Loading existing {OUTPUT_FILE}")
        merged_spec = load_yaml(OUTPUT_FILE) or {}
        
        # Validate the existing merged spec
        print(f"🔍 Validating existing {OUTPUT_FILE}")
        owner_errors = validate_spec(merged_spec, OUTPUT_FILE)
        if owner_errors:
            print(f"⚠️ Validation errors found in {OUTPUT_FILE}:")
            for err in owner_errors:
                print(f"   - {err}")
            all_errors.extend(owner_errors)
        
        # Track existing paths, operationIds, and schemas to avoid duplicates
        for path in merged_spec.get("paths", {}).keys():
            seen_paths.add(path)
        for methods in merged_spec.get("paths", {}).values():
            for method, details in methods.items():
                op_id = details.get("operationId")
                if op_id:
                    seen_operation_ids.add(op_id)
        for schema_name in merged_spec.get("components", {}).get("schemas", {}).keys():
            seen_schemas.add(schema_name)
    for file_name in os.listdir(SPECS_DIR):
        if not file_name.endswith(".yaml"):
            continue

        file_path = os.path.join(SPECS_DIR, file_name)
        print(f"🔍 Reading {file_name}")
        spec = load_yaml(file_path)
        if not spec:
            all_errors.append(f"{file_name} is empty or unreadable")
            continue
        errors = validate_spec(spec, file_name)
        all_errors.extend(errors)
        should_merge = file_name not in validated_files or file_name == "POST_openai_spec.yaml"
        if should_merge:
            specs_to_merge.append(spec)
    if all_errors:
        print("\n❌ Found validation errors:")
        for err in all_errors:
            print(f"   - {err}")
        print("❌ Aborting merge due to errors.")
        return

    for spec in specs_to_merge:
        for key, value in spec.items():
            if key not in merged_spec:
                merged_spec[key] = value
            else:
                if key.startswith("x-") and isinstance(value, dict):
                    merged_spec[key] = {**merged_spec.get(key, {}), **value}

    
        for path, methods in spec.get("paths", {}).items():
            merged_spec.setdefault("paths", {})[path] = methods
        for comp_type, comp_dict in spec.get("components", {}).items():
            merged_spec.setdefault("components", {}).setdefault(comp_type, {})
            for name, value in comp_dict.items():
                merged_spec["components"][comp_type][name] = value
    save_yaml(merged_spec, OUTPUT_FILE)
    print(f"\n✅ Merged spec written to {OUTPUT_FILE} successfully!")
    print("\n Endpoints Summary:")
    print("=" * 80)
    paths = merged_spec.get("paths", {})
    total_endpoints = 0
    endpoints_list = []
    
    for path, methods in sorted(paths.items()):
        for method in sorted(methods.keys()):
            if method.lower() in ['get', 'post', 'put', 'patch', 'delete', 'head', 'options']:
                operation_id = methods[method].get("operationId", "N/A")
                endpoints_list.append((method.upper(), path, operation_id))
                total_endpoints += 1
    
    methods_order = ['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS']
    for method in methods_order:
        method_endpoints = [ep for ep in endpoints_list if ep[0] == method]
        if method_endpoints:
            print(f"\n{method}:")
            for _, path, op_id in method_endpoints:
                print(f"  {path:50} [operationId: {op_id}]")
    
    print("\n" + "=" * 80)
    print(f" Total Endpoints: {total_endpoints}")
    print("=" * 80)
    
    update_validated_files(validated_files.union({f for f in os.listdir(SPECS_DIR) if f.endswith(".yaml")}))

if __name__ == "__main__":
    merge_specs()

