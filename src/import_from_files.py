import os

from communication_import_export import import_communication
from device_tree_import_export import import_device_tree_siblings
from entrypoint import (
    APPLICATIONS_FOLDER_NAME,
    APPLICATION_FOLDER_NAME,
    find_applications_with_paths,
    find_communication,
    get_device_entrypoints,
    get_src_folder,
)
from import_export import *
from util import *


def first_word_of_binary_line_iter(path):
    with open(path, "rb") as f:
        for raw_line in f.readlines():
            words = raw_line.strip().split()
            if len(words) > 0:
                yield words[0]


def _detect_member_folder_owner_name(dir_path):
    owners = set()
    saw_member_files = False
    for root, _, file_names in os.walk(dir_path):
        for file_name in file_names:
            filename, ext = os.path.splitext(file_name)
            if ext not in [".st", ".xml"]:
                continue

            # Any plain object file in this subtree means it is not a "member-only"
            # organisational folder and must stay on the normal import path.
            if "." not in filename:
                return None
            if filename.endswith(".gvl") or filename.endswith(".vis"):
                return None

            owners.add(filename.split(".", 1)[0])
            saw_member_files = True
            if len(owners) > 1:
                return None

    if saw_member_files and len(owners) == 1:
        return list(owners)[0]
    return None


def _find_pou_for_member_name(dir_parent_obj, parent_name):
    found = first_of_type_or_none(dir_parent_obj.find(parent_name), ObjectType.POU)
    if found is not None:
        return found

    if hasattr(dir_parent_obj, "find"):
        try:
            found = first_of_type_or_none(dir_parent_obj.find(parent_name, recursive=True), ObjectType.POU)
            if found is not None:
                return found
        except TypeError:
            pass

    current = getattr(dir_parent_obj, "parent", None)
    while current is not None:
        if hasattr(current, "find"):
            try:
                found = first_of_type_or_none(current.find(parent_name, recursive=True), ObjectType.POU)
                if found is not None:
                    return found
            except TypeError:
                pass
        current = getattr(current, "parent", None)

    return None


def import_directory(dir_path, dir_parent_obj):
    children = os.listdir(dir_path)
    # Import plain files first so top-level POUs (e.g. Portal.st) are created
    # before nested folders that may contain their members (e.g. Diagnostics/Portal.Get*.st).
    files_first = sorted(children, key=lambda x: (os.path.isdir(os.path.join(dir_path, x)), x.count("."), x))
    for child in files_first:
        import_directory_child(child, dir_path, dir_parent_obj)


def import_directory_child(child, dir_path, dir_parent_obj):
    full_path = os.path.join(dir_path, child)
    filename, ext = os.path.splitext(child)

    if os.path.isdir(full_path):
        member_owner_name = _detect_member_folder_owner_name(full_path)
        if member_owner_name is not None:
            member_owner_pou = _find_pou_for_member_name(dir_parent_obj, member_owner_name)
            if member_owner_pou is not None:
                import_folder(child, dir_path, member_owner_pou, import_directory)
                return
        import_folder(child, dir_path, dir_parent_obj, import_directory)

    if filename.endswith(".gvl"):
        if ext == ".xml":
            # this is just here to point out that the xml is imported alongside the st file
            pass
        if ext == ".st":
            import_gvl(child, dir_path, dir_parent_obj, import_directory)
    elif filename.endswith(".vis"):
        # Visualisations export with a .vis.xml suffix so they cannot collide with a
        # POU of the same name. Plain <name>.xml visualisations from older exports
        # still arrive through the bare-xml import below.
        if ext == ".xml":
            import_native(child, dir_path, dir_parent_obj, import_directory)
    elif "." in filename:
        # . means some sort of sub POU (method, action, transition, property)
        if ext == ".xml":
            import_sub_pou(child, dir_path, dir_parent_obj, import_directory)
        if ext == ".st":
            # Filename suffix selects the sub-POU kind. "action" / "transition" are
            # reserved IEC keywords so they can't collide with a method name.
            if filename.endswith(".action"):
                import_action_st(child, dir_path, dir_parent_obj, import_directory)
            elif filename.endswith(".transition"):
                import_transition_st(child, dir_path, dir_parent_obj, import_directory)
            else:
                import_method_st(child, dir_path, dir_parent_obj, import_directory)
    else:
        if ext == ".xml":
            import_native(child, dir_path, dir_parent_obj, import_directory)
        if ext == ".st":
            # Have to check for keywords to determine if POU or DUT.
            # Finish (close) this read before dispatching: the import functions re-open
            # the same file, and IronPython's io.open holds a .NET file lock that makes
            # a nested open of an already-open file fail with a sharing violation.
            kind = None
            for word in first_word_of_binary_line_iter(full_path):
                if word == "TYPE":
                    kind = "dut"
                    break

                if word in ["PROGRAM", "FUNCTION_BLOCK", "FUNCTION"]:
                    kind = "pou"
                    break

            if kind == "dut":
                import_dut(child, dir_path, dir_parent_obj, import_directory)
            elif kind == "pou":
                import_pou_st(child, dir_path, dir_parent_obj, import_directory)


def import_from_files(project):
    src_folder = get_src_folder(project)
    print("Reading from: " + src_folder)
    assert_path_exists(src_folder)

    for device_obj in get_device_entrypoints(project):
        device_folder = os.path.join(src_folder, device_obj.get_name())
        assert_path_exists(device_folder)

        applications_with_paths = find_applications_with_paths(device_obj)
        legacy_application_folder = os.path.join(device_folder, APPLICATION_FOLDER_NAME)
        applications_root_folder = os.path.join(device_folder, APPLICATIONS_FOLDER_NAME)
        has_legacy_layout = os.path.exists(legacy_application_folder)
        has_multi_layout = os.path.exists(applications_root_folder)

        if has_multi_layout:
            for application_obj, application_path in applications_with_paths:
                application_folder = os.path.join(applications_root_folder, *application_path)
                assert_path_exists(application_folder)
                remove_tracked_objects(application_obj.get_children())
                import_directory(application_folder, application_obj)
        elif has_legacy_layout:
            if len(applications_with_paths) != 1:
                raise ValueError(
                    "Found "
                    + str(len(applications_with_paths))
                    + " applications inside "
                    + device_obj.get_name()
                    + " but export has only one '"
                    + APPLICATION_FOLDER_NAME
                    + "' folder. Re-run Export To Files to migrate to the '"
                    + APPLICATIONS_FOLDER_NAME
                    + "' layout."
                )

            application_obj, _ = applications_with_paths[0]
            remove_tracked_objects(application_obj.get_children())
            import_directory(legacy_application_folder, application_obj)
        else:
            raise ValueError(
                "Missing application export for "
                + device_obj.get_name()
                + ". Expected '"
                + APPLICATION_FOLDER_NAME
                + "' or '"
                + APPLICATIONS_FOLDER_NAME
                + "' folder."
            )

        communication = find_communication(device_obj)
        if communication is not None:
            import_communication(communication, device_folder)

        import_device_tree_siblings(device_obj, device_folder)
