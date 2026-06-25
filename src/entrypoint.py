# REMEMBER: this is python 2.7
from object_type import ObjectType, get_object_type
from util import *

APPLICATION_FOLDER_NAME = "application"
APPLICATIONS_FOLDER_NAME = "applications"
APPLICATION_NODE_NAMES = ["Application", u"\u041f\u0440\u0438\u043b\u043e\u0436\u0435\u043d\u0438\u0435"]
COMMUNICATION_NODE_NAMES = ["Communication", u"\u041a\u043e\u043c\u043c\u0443\u043d\u0438\u043a\u0430\u0446\u0438\u044f"]
APPLICATION_MARKER_CHILD_TYPES = [ObjectType.TASK_CONFIGURATION, ObjectType.LIBRARY_MANAGER]


def get_src_folder(project):
    working_dir = os.path.dirname(project.path)
    project_name, project_extension = os.path.splitext(os.path.basename(project.path))
    src_folder = os.path.join(working_dir, project_name)

    return src_folder


def get_device_entrypoints(project):
    children = project.get_children()
    for child in children:
        if len(child.get_children()) < 1:
            continue

        if get_object_type(child) != ObjectType.DEVICE:
            continue

        yield child


def _has_direct_child_any_type(parent_obj, object_types):
    for child in parent_obj.get_children():
        if get_object_type(child) in object_types:
            return True
    return False


def _append_unique_object(obj_list, new_obj):
    for existing_obj in obj_list:
        if existing_obj == new_obj:
            return
    obj_list.append(new_obj)


def _find_named_descendants_with_paths(root_obj, names):
    found = []
    for name in names:
        for obj in root_obj.find(name, recursive=True):
            _append_unique_object(found, obj)

    results = []
    for obj in found:
        results.append((obj, _find_path_to_child(root_obj, obj)))
    return results


def find_applications_with_paths(device_obj):
    candidates = []
    stack = [(device_obj, [])]
    while len(stack) > 0:
        current, path = stack.pop()
        for child in current.get_children():
            child_path = path + [child.get_name()]
            stack.append((child, child_path))

            if _has_direct_child_any_type(child, APPLICATION_MARKER_CHILD_TYPES):
                candidates.append((child, child_path))

    if len(candidates) < 1:
        # Some projects keep a locale-specific Application node name but move the
        # object deeper in the device tree.
        candidates = _find_named_descendants_with_paths(device_obj, APPLICATION_NODE_NAMES)

    if len(candidates) < 1:
        raise ValueError("Couldn't find any Application inside " + device_obj.get_name())

    # Stable processing order keeps export/import deterministic.
    candidates.sort(key=lambda pair: "\\".join(pair[1]))
    return candidates


def _find_path_to_child(root_obj, target_obj):
    stack = [(root_obj, [])]
    while len(stack) > 0:
        current, path = stack.pop()
        for child in current.get_children():
            child_path = path + [child.get_name()]
            if child == target_obj:
                return child_path
            stack.append((child, child_path))
    raise ValueError("Couldn't resolve path for " + target_obj.get_name())


def find_applications(device_obj):
    return [pair[0] for pair in find_applications_with_paths(device_obj)]


def find_application(device_obj):
    applications = find_applications(device_obj)
    if len(applications) != 1:
        names = ", ".join([app.get_name() for app in applications])
        raise ValueError(
            "Found "
            + str(len(applications))
            + " application entrypoints inside "
            + device_obj.get_name()
            + ": "
            + names
            + ". This call expects exactly one."
        )
    return applications[0]


def find_communication(device_obj):
    # Not every device has a Communication object - depends on the device package.
    # Callers must treat None as "skip the communication step".
    candidates = _find_named_descendants_with_paths(device_obj, COMMUNICATION_NODE_NAMES)
    if len(candidates) < 1:
        return None
    candidates.sort(key=lambda pair: "\\".join(pair[1]))
    return candidates[0][0]
