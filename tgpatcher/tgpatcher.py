#!/data/data/com.termux/files/usr/bin/python

# Telegram Patcher script in python
# @author: Abhi (@AbhiTheModder)

# Patch credits:  @Zylern_OP, @rezaAa1177, @AbhiTheModder and Nekogram


import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

try:
    import yaml
    from sigmatcher.analysis import create_analyzers
    from sigmatcher.definitions import DEFINITIONS_TYPE_ADAPTER
    from sigmatcher.errors import SigmatcherError
except ImportError:
    create_analyzers = None

RED = "\033[0;31m"
GREEN = "\033[0;32m"
YELLOW = "\033[1;33m"
BLUE = "\033[0;34m"
NC = "\033[0m"  # No Color

HOOK_SMALI = """
.class public Lorg/telegram/abhi/Hook;
.super Ljava/lang/Object;
.source "SourceFile"


# static fields
.field public static candelMessages:Z


# direct methods
.method public constructor <init>()V
    .registers 1

    invoke-direct {p0}, Ljava/lang/Object;-><init>()V

    return-void
.end method

.method public static hook(Landroid/content/Context;)V
    .registers 2

    const/4 v0, 0x1

    invoke-static {p0, v0}, Lorg/telegram/abhi/Hook;->setCanDelMessages(Landroid/content/Context;Z)V

    return-void
.end method

.method public static setCanDelMessages(Landroid/content/Context;Z)V
    .registers 4

    sput-boolean p1, Lorg/telegram/abhi/Hook;->candelMessages:Z

    if-eqz p0, :cond_8

    const-string v0, "mainconfig"

    const/4 v1, 0x0

    invoke-virtual {p0, v0, v1}, Landroid/content/Context;->getSharedPreferences(Ljava/lang/String;I)Landroid/content/SharedPreferences;

    move-result-object v0

    invoke-interface {v0}, Landroid/content/SharedPreferences;->edit()Landroid/content/SharedPreferences$Editor;

    move-result-object v0

    const-string v1, "candelMessages"

    invoke-interface {v0, v1, p1}, Landroid/content/SharedPreferences$Editor;->putBoolean(Ljava/lang/String;Z)Landroid/content/SharedPreferences$Editor;

    move-result-object v0

    invoke-interface {v0}, Landroid/content/SharedPreferences$Editor;->apply()V

    :cond_8
    return-void
.end method

.method public static unhook(Landroid/content/Context;)V
    .registers 2

    sget-boolean v0, Lorg/telegram/abhi/Hook;->candelMessages:Z

    if-eqz v0, :cond_8

    const/4 v0, 0x0

    invoke-static {p0, v0}, Lorg/telegram/abhi/Hook;->setCanDelMessages(Landroid/content/Context;Z)V

    :cond_8
    return-void
.end method
"""


class NoMethodFoundError(Exception):
    """Exception raised when the method is not found in the file."""


def find_smali_file(root_directory, target_file):
    """Recursively search for the target file within the root directory."""
    for dirpath, _, filenames in os.walk(root_directory):
        if target_file in filenames:
            return os.path.join(dirpath, target_file)
    return None


def find_smali_file_by_method(root_directory, method_name):
    """Recursively search for the method in any smali file within the root directory."""
    for dirpath, _, filenames in os.walk(root_directory):
        for filename in filenames:
            if filename.endswith(".smali"):
                file_path = os.path.join(dirpath, filename)
                with open(file_path, "r") as file:
                    file_content = file.read()
                    if method_name in file_content:
                        return file_path
    return None


def find_method_declaration(file_path, descriptor):
    with open(file_path) as file:
        declarations = [
            line.removeprefix(".method ").strip()
            for line in file
            if line.startswith(".method ") and line.split()[-1] == descriptor
        ]
    if len(declarations) == 1:
        return declarations[0]
    return None


def _load_sigmatcher_analyzers(root_directory):
    """Create Sigmatcher analyzers for telegram-signatures.yaml, or None if unavailable."""
    if create_analyzers is None:
        return None
    if not shutil.which("rg"):
        return None
    signatures = Path(__file__).with_name("telegram-signatures.yaml")
    definitions = DEFINITIONS_TYPE_ADAPTER.validate_python(
        yaml.safe_load(signatures.read_text())
    )
    return create_analyzers(definitions, Path(root_directory), app_version=None)


def _resolve_analyzer(analyzers, name, results):
    """Analyze ``name`` after recursively analyzing its dependencies (Sigmatcher macros)."""
    if name in results:
        return results[name]
    analyzer = analyzers[name]
    for dependency in analyzer.dependencies:
        if dependency not in results:
            _resolve_analyzer(analyzers, dependency, results)
    result = analyzer.analyze(results)
    results[name] = result
    return result


def resolve_matched_field(root_directory, class_name, field_name):
    """Resolve a renamed field via Sigmatcher; return (owner_java, new_field_name) or None."""
    analyzers = _load_sigmatcher_analyzers(root_directory)
    if analyzers is None:
        return None
    results = {}
    try:
        matched_class = _resolve_analyzer(analyzers, class_name, results)
        matched_field = _resolve_analyzer(
            analyzers, f"{class_name}.fields.{field_name}", results
        )
    except (SigmatcherError, KeyError) as error:
        print(f"{YELLOW}WARN: {NC}{class_name}.fields.{field_name}: {error}")
        return None
    cls = matched_class.new
    if cls.package:
        owner = f"L{cls.package.replace('.', '/')}/{cls.name};"
    else:
        owner = f"L{cls.name};"
    return owner, matched_field.new.name


def apply_matched_patch(
    root_directory,
    class_name,
    descriptor,
    modification_function,
    definition_name=None,
    warn_on_failure=True,
):
    """Try the original declaration, then resolve its signature in decoded smali.

    Returns True when the modifier was invoked.
    """
    file_path = find_smali_file(root_directory, f"{class_name}.smali")
    if file_path:
        declaration = find_method_declaration(file_path, descriptor)
        if declaration:
            modification_function(file_path, declaration)
            return True

    method_name = descriptor.split("(", 1)[0]
    definition_name = definition_name or method_name
    target = f"{class_name}.{method_name}"
    analyzers = _load_sigmatcher_analyzers(root_directory)
    if analyzers is None:
        if warn_on_failure:
            if create_analyzers is None:
                print(
                    f"{YELLOW}WARN: {NC}{target} needs Sigmatcher. "
                    "Install requirements.txt for obfuscated builds."
                )
            else:
                print(
                    f"{YELLOW}WARN: {NC}{target} needs ripgrep for signature matching."
                )
        return False

    results = {}
    try:
        matched_class = _resolve_analyzer(analyzers, class_name, results)
        matched_method = _resolve_analyzer(
            analyzers, f"{class_name}.methods.{definition_name}", results
        )
    except SigmatcherError as error:
        if warn_on_failure:
            print(f"{YELLOW}WARN: {NC}{error.analyzer_name}: {error.short_message()}")
        return False
    except KeyError:
        if warn_on_failure:
            print(f"{YELLOW}WARN: {NC}{target}: no signature definition found.")
        return False

    file_path = matched_class.smali_file
    declaration = find_method_declaration(file_path, matched_method.new.java)
    if not declaration:
        if warn_on_failure:
            print(
                f"{YELLOW}WARN: {NC}{target}: expected one declaration for "
                f"{matched_method.new.java} in {file_path}."
            )
        return False
    owner = matched_class.new.full_name.lstrip(".").replace(".", "/")
    print(f"{GREEN}INFO: {NC}Matched {target} to L{owner};->{matched_method.new.java}")
    modification_function(file_path, declaration)
    return True


def modify_method_return(file_path, declaration, value, marker):
    """Replace a method body with ``return <value>`` (bool/int), keeping its declaration."""
    new_method_code = [
        f".method {declaration}\n",
        "    .locals 1\n",
        f"    # tgpatcher: {marker}\n",
        f"    const/4 v0, {value}\n",
        "    return v0\n",
        ".end method\n",
    ]
    try:
        modify_method(file_path, declaration, new_method_code)
    except NoMethodFoundError as e:
        print(e)


def modify_method_return_object(file_path, declaration, marker):
    """Replace a method body with ``return-object null``, keeping its declaration."""
    new_method_code = [
        f".method {declaration}\n",
        "    .locals 1\n",
        f"    # tgpatcher: {marker}\n",
        "    const/4 v0, 0x0\n",
        "    return-object v0\n",
        ".end method\n",
    ]
    try:
        modify_method(file_path, declaration, new_method_code)
    except NoMethodFoundError as e:
        print(e)


def modify_method(file_path, method_name, new_method_code):
    """Modify the method in the smali file."""
    with open(file_path, "r") as file:
        lines = file.readlines()

    in_method = False
    new_lines = []
    method_found = False

    for line in lines:
        if f".method {method_name}" in line:
            in_method = True
            method_found = True
            new_lines.extend(new_method_code)
            continue

        if in_method:
            if ".end method" in line:
                in_method = False
            continue

        new_lines.append(line)

    if method_found:
        if new_lines != lines:
            with open(file_path, "w") as file:
                file.writelines(new_lines)
        print(f"{GREEN}INFO: {NC}Method {method_name} modified successfully.")
    else:
        raise NoMethodFoundError(
            f"{YELLOW}WARN: {NC}Method {method_name} not found in the file."
        )


def copy_method(file_path, original_method_name, new_method_name):
    """Copy the method in the smali file."""
    with open(file_path, "r") as file:
        lines = file.readlines()

    in_method = False
    method_found = False
    method_lines = []

    for line in lines:
        if f".method {original_method_name}" in line:
            in_method = True
            method_found = True
            method_lines.append(line.replace(original_method_name, new_method_name))
            continue

        if in_method:
            method_lines.append(line)
            if ".end method" in line:
                in_method = False

    if method_found:
        with open(file_path, "a") as file:
            file.writelines(method_lines)
        print(
            f"{GREEN}INFO: {NC}Method {original_method_name} copied to {new_method_name} successfully."
        )
    else:
        print(f"{YELLOW}WARN: {NC}Method {original_method_name} not found in the file.")


def apply_regex(root_directory, search_pattern, replace_pattern, file_path=None):
    """Apply a regex search and replace patch across all smali files in the root directory or a specific file."""
    pattern = re.compile(search_pattern)

    if file_path:
        with open(file_path, "r") as file:
            file_content = file.read()

        new_content = pattern.sub(replace_pattern, file_content)

        if new_content != file_content:
            with open(file_path, "w") as file:
                file.write(new_content)
            print(f"{GREEN}INFO: {NC}Applied regex patch to {file_path}")
    else:
        for dirpath, _, filenames in os.walk(root_directory):
            for filename in filenames:
                if filename.endswith(".smali"):
                    file_path = os.path.join(dirpath, filename)
                    with open(file_path, "r") as file:
                        file_content = file.read()

                    new_content = pattern.sub(replace_pattern, file_content)

                    if new_content != file_content:
                        with open(file_path, "w") as file:
                            file.write(new_content)
                        print(f"{GREEN}INFO: {NC}Applied regex patch to {file_path}")


def apply_isRestrictedMessage(root_directory):
    """Access Banned Channels [Related]: force MessageObject.isRestrictedMessage reads to false."""
    resolved = resolve_matched_field(
        root_directory, "MessageObject", "isRestrictedMessage"
    )
    if resolved:
        owner, field_name = resolved
        search_pattern = (
            rf"(iget-boolean\s([vp]\d+)\,\s([vp]\d+)\,\s{re.escape(owner)}->"
            rf"{re.escape(field_name)}:Z)(?!\s*\n\s*const \2, 0x0)"
        )
        print(
            f"{GREEN}INFO: {NC}Resolved MessageObject.isRestrictedMessage to {owner}->{field_name}:Z"
        )
        apply_regex(root_directory, search_pattern, r"\1\nconst \2, 0x0")
        return
    search_pattern = r"(iget-boolean\s([v|p]\d+)\, ([v|p]\d+)\, Lorg/telegram/.*isRestrictedMessage:Z)(?!\s*\n\s*const \2, 0x0)"
    replace_pattern = r"\1\nconst \2, 0x0"
    apply_regex(root_directory, search_pattern, replace_pattern)


def apply_enableSavingMedia(root_directory):
    """Enabling Saving Media Everywhere"""
    search_pattern = r"(iget-boolean\s([v|p]\d+)\, ([v|p]\d+)\, \S+;->noforwards:Z)(?!\s*\n\s*const \2, 0x0)"
    replace_pattern = r"\1\nconst \2, 0x0"
    apply_regex(root_directory, search_pattern, replace_pattern)


def modify_premium_features_blocked(file_path, declaration):
    """Make premiumFeaturesBlocked return false."""
    modify_method_return(file_path, declaration, "0x0", "premiumFeaturesBlocked")


def apply_EnableScreenshots(root_directory):
    """Enables Screenshots"""
    initial_search_pattern = r"Landroid/view/Window;->.*Flags"
    secondary_search_pattern = r"const/16 (.*), 0x2000"
    replace_pattern = r"const/16 \1, 0x0"

    for dirpath, _, filenames in os.walk(root_directory):
        for filename in filenames:
            if filename.endswith(".smali"):
                file_path = os.path.join(dirpath, filename)
                with open(file_path, "r") as file:
                    file_content = file.read()

                initial_matches = re.findall(initial_search_pattern, file_content)

                if initial_matches:
                    new_content = file_content
                    for match in initial_matches:
                        new_content = re.sub(
                            secondary_search_pattern, replace_pattern, new_content
                        )

                    if new_content != file_content:
                        with open(file_path, "w") as file:
                            file.write(new_content)
                        print(
                            f"{GREEN}INFO: {NC}Applied windowFlags patch to {file_path}"
                        )


def modify_premium_purchase_blocked(file_path, declaration):
    """Make premiumPurchaseBlocked return false."""
    modify_method_return(file_path, declaration, "0x0", "premiumPurchaseBlocked")


def apply_premiumLocked(root_directory):
    """Make premiumLocked checks return false via their MessagesController methods."""
    matched = apply_matched_patch(
        root_directory,
        "MessagesController",
        "premiumFeaturesBlocked()Z",
        modify_premium_features_blocked,
        warn_on_failure=False,
    )
    matched = (
        apply_matched_patch(
            root_directory,
            "MessagesController",
            "premiumPurchaseBlocked()Z",
            modify_premium_purchase_blocked,
            warn_on_failure=False,
        )
        or matched
    )
    if not matched:
        search_pattern = r"(iget-boolean\s([v|p]\d+)\, ([v|p]\d+)\, Lorg/telegram/.*premiumLocked:Z)(?!\s*\n\s*const \2, 0x0)"
        replace_pattern = r"\1\nconst \2, 0x0"
        apply_regex(root_directory, search_pattern, replace_pattern)


def apply_EnableScreenshots2(root_directory):
    """Enables Screenshots via the SharedConfig allowScreenCapture field (Sigmatcher-resolved)."""
    resolved = resolve_matched_field(
        root_directory, "SharedConfig", "allowScreenCapture"
    )
    if resolved:
        owner, field_name = resolved
        search_pattern = (
            rf"(sget-boolean\s([vp]\d+)\,\s{re.escape(owner)}->"
            rf"{re.escape(field_name)}:Z)(?!\s*\n\s*const \2, 0x1)"
        )
        print(
            f"{GREEN}INFO: {NC}Resolved SharedConfig.allowScreenCapture to {owner}->{field_name}:Z"
        )
        apply_regex(root_directory, search_pattern, r"\1\nconst \2, 0x1")

    search_pattern1 = r"(sget-boolean\s([v|p]\d+).*SharedConfig;->allowScreenCapture:Z)(?!\s*\n\s*const \2, 0x1)"
    replace_pattern1 = r"\1\nconst \2, 0x1"

    search_pattern2 = r"(iget-boolean\s([v|p]\d+)\, ([v|p]\d+)\, Lorg/telegram/ui/.*allowScreenshots:Z)(?!\s*\n\s*const \2, 0x1)"
    replace_pattern2 = r"\1\nconst \2, 0x1"

    for dirpath, _, filenames in os.walk(root_directory):
        for filename in filenames:
            if filename.endswith(".smali"):
                file_path = os.path.join(dirpath, filename)
                with open(file_path, "r") as file:
                    file_content = file.read()

                new_content = re.sub(search_pattern1, replace_pattern1, file_content)

                new_content = re.sub(search_pattern2, replace_pattern2, new_content)

                if new_content != file_content:
                    with open(file_path, "w") as file:
                        file.write(new_content)
                    print(
                        f"{GREEN}INFO: {NC}Applied allowScreenCapture patch to {file_path}"
                    )


def apply_EnableScreenshots3(root_directory):
    """Enables Screenshots"""
    search_pattern = r"or-int/lit16\s+([vp]\d+),\s+([vp]\d+),\s+0x2000"
    replace_pattern = r"or-int/lit16 \1, \1, 0x0"

    search_pattern2 = r"-0x7ffedef8"
    replace_pattern2 = r"-0x7ffefef8"

    secret_media_viewer_path = find_smali_file(
        root_directory, "SecretMediaViewer.smali"
    )
    if secret_media_viewer_path:
        apply_regex(
            root_directory, search_pattern, replace_pattern, secret_media_viewer_path
        )
        apply_regex(
            root_directory, search_pattern2, replace_pattern2, secret_media_viewer_path
        )

    photo_viewer_path = find_smali_file(root_directory, "PhotoViewer.smali")
    if photo_viewer_path:
        apply_regex(root_directory, search_pattern, replace_pattern, photo_viewer_path)


def modify_isPremium(file_path, declaration):
    """Modify isPremium method to return true."""
    modify_method_return(file_path, declaration, "0x1", "isPremium")


def _hook_smali_path(messages_storage_path):
    """Dex root for a smali file: .../smali[/classesN]/org/telegram/abhi/Hook.smali."""
    parts = list(Path(messages_storage_path).parts)
    smali_index = max(
        i for i, part in enumerate(parts) if part == "smali" or part.startswith("smali")
    )
    root = parts[: smali_index + 1]
    if smali_index + 1 < len(parts) and parts[smali_index + 1].startswith("classes"):
        root.append(parts[smali_index + 1])
    return Path(*root, "org", "telegram", "abhi", "Hook.smali")


def modify_del_oncreate_method(file_path, declaration):
    """Load Hook.candelMessages from SharedPreferences at LaunchActivity startup."""
    content = Path(file_path).read_text()
    method = re.search(
        rf"(?ms)^\.method {re.escape(declaration)}\n.*?^\.end method$", content
    )
    if not method:
        print(f"{YELLOW}WARN: {NC}Method {declaration} not found in {file_path}.")
        return
    body = method[0]
    if "# tgpatcher: anti-delete startup" in body:
        print(f"{GREEN}INFO: {NC}Method {declaration} already patched.")
        return
    locals_match = re.search(r"(?m)^[ \t]*\.locals[ \t]+\d+[ \t]*$", body)
    if not locals_match:
        print(f"{YELLOW}WARN: {NC}Unexpected onCreate frame in {file_path}; skipping.")
        return
    new_codes = (
        "\n    # tgpatcher: anti-delete startup\n"
        "    move-object/from16 v1, p0\n"
        "    invoke-virtual {v1}, Landroid/app/Activity;->getApplicationContext()Landroid/content/Context;\n"
        "    move-result-object v1\n"
        '    const-string v0, "mainconfig"\n'
        "    const/4 v2, 0x0\n"
        "    invoke-virtual {v1, v0, v2}, Landroid/content/Context;->getSharedPreferences(Ljava/lang/String;I)Landroid/content/SharedPreferences;\n"
        "    move-result-object v1\n"
        '    const-string v0, "candelMessages"\n'
        "    const/4 v2, 0x0\n"
        "    invoke-interface {v1, v0, v2}, Landroid/content/SharedPreferences;->getBoolean(Ljava/lang/String;Z)Z\n"
        "    move-result v0\n"
        "    sput-boolean v0, Lorg/telegram/abhi/Hook;->candelMessages:Z\n"
    )
    patched = body[: locals_match.end()] + new_codes + body[locals_match.end() :]
    Path(file_path).write_text(
        content[: method.start()] + patched + content[method.end() :]
    )
    print(f"{GREEN}INFO: {NC}Method {declaration} modified successfully.")


def create_delcopy_method(file_path):
    """Copy TextCell.setTextAndCheck to setTextAndCheck2 with the toggle behaviour."""
    method_name = "public setTextAndCheck2(Ljava/lang/CharSequence;ZZ)V"
    original_name = "public setTextAndCheck(Ljava/lang/CharSequence;ZZ)V"
    content = Path(file_path).read_text()
    existing_copy = re.search(
        rf"(?ms)^\.method {re.escape(method_name)}\n.*?^\.end method$", content
    )
    if existing_copy and "cond_tgpatcher_skip" in existing_copy[0]:
        print(f"{GREEN}INFO: {NC}Method {method_name} already patched.")
        return True
    if existing_copy:
        print(f"{GREEN}INFO: {NC}Replacing outdated setter copy in {file_path}.")
        Path(file_path).write_text(
            content[: existing_copy.start()] + content[existing_copy.end() :]
        )
    copy_method(file_path, original_name, method_name)

    with open(file_path, "r") as file:
        lines = file.readlines()

    new_lines = []
    in_method = False
    method_found = False
    preserved_reg = "p0"
    new_codes = None

    for line in lines:
        if f".method {method_name}" in line:
            in_method = True
            method_found = True
            new_lines.append(line)
            continue

        if in_method:
            if ".locals" in line and new_codes is None:
                locals_value = int(re.search(r"\.locals\s+(\d+)", line)[1])
                preserved_reg = f"v{max(locals_value, 3)}"
                preserved_checked = f"v{max(locals_value, 3) + 1}"
                new_codes = _anti_toggle_hook_code(preserved_reg, preserved_checked)
                new_lines.append(
                    re.sub(
                        r"(\.locals\s+)\d+",
                        rf"\g<1>{max(locals_value, 3) + 2}",
                        line,
                    )
                )
                new_lines.append(f"    move-object {preserved_reg}, p0\n")
                new_lines.append(f"    move {preserved_checked}, p2\n")
                continue
            if "return-void" in line:
                new_lines.extend(
                    new_codes or _anti_toggle_hook_code(preserved_reg, "p2")
                )
            else:
                new_lines.append(line)

            if ".end method" in line:
                in_method = False

            continue

        new_lines.append(line)

    if method_found:
        with open(file_path, "w") as file:
            file.writelines(new_lines)
        print(f"{GREEN}INFO: {NC}Method {method_name} modified successfully.")
        return True
    print(f"{YELLOW}WARN: {NC}Method {method_name} not found in the file.")
    return False


def modify_isPremium_stories(file_path, declaration):
    """Modify isPremium(J) method in StoriesController to return true."""
    modify_method_return(file_path, declaration, "0x1", "isPremiumStories")


def modify_getCertificateSHA256Fingerprint(file_path, declaration):
    """Modify getCertificateSHA256Fingerprint method to return the official fingerprint."""
    new_method_code = [
        f".method {declaration}\n",
        "    .locals 1\n",
        "    # tgpatcher: getCertificateSHA256Fingerprint\n",
        '    const-string v0, "49C1522548EBACD46CE322B6FD47F6092BB745D0F88082145CAF35E14DCC38E1"\n',
        "    return-object v0\n",
        ".end method\n",
    ]
    try:
        modify_method(file_path, declaration, new_method_code)
    except NoMethodFoundError as e:
        print(e)


def modify_markStories_method(file_path, declaration):
    """Suppress the outgoing story read receipt and keep local read updates."""
    file_path = Path(file_path)
    content = file_path.read_text()
    method = re.search(
        rf"(?ms)^\.method {re.escape(declaration)}\n.*?^\.end method$", content
    )
    if not method:
        print(f"{YELLOW}WARN: {NC}Method {declaration} not found in {file_path}.")
        return

    body = method[0]
    marker = "    # tgpatcher: markStoryAsRead"
    if marker in body:
        print(f"{GREEN}INFO: {NC}Method {declaration} already patched.")
        return

    requests = list(
        re.finditer(
            r"(?m)^[ \t]*invoke-virtual(?:/range)? \{[^}\n]+\}, "
            r"Lorg/telegram/tgnet/ConnectionsManager;->sendRequest\("
            r"L[^;\s]+;Lorg/telegram/tgnet/RequestDelegate;\)I$",
            body,
        )
    )
    if (
        len(requests) != 1
        or body.count("/ConnectionsManager;->sendRequest(") != 1
        or re.match(
            r"\n(?:[ \t]*(?:\.line \d+|#[^\n]*)?\n)*[ \t]*move-result\b",
            body[requests[0].end() :],
        )
    ):
        print(f"{YELLOW}WARN: {NC}Unexpected story read request layout in {file_path}.")
        return

    request = requests[0]
    patched = body[: request.start()] + marker + body[request.end() :]
    file_path.write_text(content[: method.start()] + patched + content[method.end() :])
    print(f"{GREEN}INFO: {NC}Method {declaration} modified successfully.")


def modify_isPremiumFeatureAvailable_method(file_path, declaration):
    """Modify isPremiumFeatureAvailable method to always return true."""
    modify_method_return(file_path, declaration, "0x1", "isPremiumFeatureAvailable")


def modify_is_secret_media(file_path, declaration):
    """Modify MessageObject.isSecretMedia() to return false."""
    modify_method_return(file_path, declaration, "0x0", "isSecretMedia")


def modify_updateParams_method(file_path, method_name):
    """Use the fast download parameters in the default branch."""
    file_path = Path(file_path)
    content = file_path.read_text()
    method = re.search(
        rf"(?ms)^\.method {re.escape(method_name)}\n.*?^\.end method$", content
    )
    if not method:
        print(f"{YELLOW}WARN: {NC}Method {method_name} not found in {file_path}.")
        return
    body = method[0]
    if "# tgpatcher: updateParams" in body:
        print(f"{GREEN}INFO: {NC}Method {method_name} already patched.")
        return

    gap = r"\n(?:[ \t]*(?:\.line \d+|#[^\n]*)?\n)*"
    chunk_const = r"const(?:/high16)?"
    request_const = r"const(?:/4|/16)?"
    jump = r"goto(?:/16|/32)?"
    branches = re.compile(
        rf"(?m)^[ \t]+{chunk_const} (?P<size_reg>[vp]\d+), 0x80000{gap}"
        rf"[ \t]+iput (?P=size_reg), p0, (?P<chunk>\S+->\S+:I){gap}"
        rf"(?:[ \t]+{request_const} (?P<count_init>[vp]\d+), 0x8{gap})?"
        rf"[ \t]+(?P<store>iput(?:-byte)?) (?P<count_reg>[vp]\d+), p0, (?P<requests>\S+){gap}"
        rf"[ \t]+(?P=store) (?P=count_reg), p0, (?P<requests_big>\S+){gap}"
        rf"[ \t]+{jump} (?P<join>:\w+){gap}[ \t]+:\w+{gap}"
        rf"(?P<default>"
        rf"(?:[ \t]+{chunk_const} (?P<default_init>[vp]\d+), 0x20000{gap})?"
        rf"[ \t]+iput (?P<default_size>[vp]\d+), p0, (?P=chunk){gap}"
        rf"[ \t]+{request_const} (?P<default_count>[vp]\d+), 0x4{gap}"
        rf"[ \t]+(?P=store) (?P=default_count), p0, (?P=requests){gap}"
        rf"[ \t]+(?P=store) (?P=default_count), p0, (?P=requests_big){gap}"
        rf"(?:[ \t]+move (?P=size_reg), (?P=default_size){gap})?"
        rf")[ \t]+(?P=join)$"
    )
    # Some builds merge the request-count stores behind a common label.
    shared_stores = re.compile(
        rf"(?m)^[ \t]+{chunk_const} (?P<size_reg>[vp]\d+), 0x80000{gap}"
        rf"[ \t]+iput (?P=size_reg), p0, (?P<chunk>\S+->\S+:I){gap}"
        rf"[ \t]+{request_const} (?P<count_reg>[vp]\d+), 0x8{gap}"
        rf"[ \t]+(?P<store_label>:\w+){gap}"
        rf"[ \t]+(?P<store>iput(?:-byte)?) (?P=count_reg), p0, \S+->\S+:[IB]{gap}"
        rf"[ \t]+(?P=store) (?P=count_reg), p0, \S+->\S+:[IB]{gap}"
        rf"[ \t]+{jump} (?P<join>:\w+){gap}[ \t]+:\w+{gap}"
        rf"(?P<default>"
        rf"[ \t]+{chunk_const} (?P<default_size>[vp]\d+), 0x20000{gap}"
        rf"[ \t]+iput (?P=default_size), p0, (?P=chunk){gap}"
        rf"[ \t]+{request_const} (?P=count_reg), 0x4{gap}"
        rf")[ \t]+{jump} (?P=store_label){gap}[ \t]+(?P=join)$"
    )
    matches = [*branches.finditer(body), *shared_stores.finditer(body)]
    if len(matches) != 1:
        print(
            f"{YELLOW}WARN: {NC}Expected one download parameter layout in {file_path} "
            f"({method_name}), found {len(matches)}."
        )
        return

    branch = matches[0]
    size_reg = branch["default_size"]
    count_reg = branch["count_reg"]
    if branch.re is branches:
        prefix = body[: branch.start()]
        count_initialized = branch["count_init"] == count_reg or (
            branch["count_init"] is None
            and re.search(rf"(?m)^[ \t]+{request_const} {count_reg}, 0x8$", prefix)
        )
        size_initialized = branch["default_init"] == size_reg or (
            branch["default_init"] is None
            and re.search(rf"(?m)^[ \t]+{chunk_const} {size_reg}, 0x20000$", prefix)
        )
        if not (count_initialized and size_initialized):
            print(
                f"{YELLOW}WARN: {NC}Unexpected download parameter registers in "
                f"{file_path} ({method_name})."
            )
            return
        # Use the fast branch's output register at the join. R8 can keep
        # the default size register live for the separate story override.
        size_reg = branch["size_reg"]

    replacement = (
        "    # tgpatcher: updateParams\n"
        f"    const/high16 {size_reg}, 0x80000\n\n"
        f"    iput {size_reg}, p0, {branch['chunk']}\n\n"
        f"    const/16 {count_reg}, 0x8\n\n"
    )
    if branch.re is branches:
        replacement += (
            f"    {branch['store']} {count_reg}, p0, {branch['requests']}\n\n"
            f"    {branch['store']} {count_reg}, p0, {branch['requests_big']}\n\n"
        )
    body = body[: branch.start("default")] + replacement + body[branch.end("default") :]
    file_path.write_text(content[: method.start()] + body + content[method.end() :])
    print(f"{GREEN}INFO: {NC}Method {method_name} modified successfully.")


# ONly apply below one in Plus Messenger, Telegram will crash if you do so
# def modify_markAsReadStories(file_path):
#     """Modify the smali file to change the iget-boolean and if-nez lines."""
#     with open(file_path, "r") as file:
#         lines = file.readlines()

#     new_lines = []
#     in_method = False
#     method_found = False
#     cond_label_pattern = re.compile(r":cond_\d")
#     register_pattern = re.compile(r"v\d+")

#     for line in lines:
#         if (
#             "iget-boolean" in line
#             and "Lorg/telegram/tgnet/TLRPC$User;->premium:Z" in line
#         ):
#             method_found = True
#             new_lines.append(line)
#             new_lines.append("    const/4 v9, 0x1\n")
#         elif "if-nez" in line and cond_label_pattern.search(line):
#             new_lines.append(line)
#         else:
#             new_lines.append(line)


#         # if method_found:
#         #     with open(file_path, "w") as file:
#         #         file.writelines(new_lines)
#         #     new_method_code = [
#         #         ".method private updateButton(Z)V\n",
#         #         ".locals 5\n",
#         #         "const/4 v0, 0x0\n",
#         #         "const/4 v2, 0x1\n",
#         #         "iput-boolean v2, p0, Lorg/telegram/ui/Stories/StealthModeAlert;->stealthModeIsActive:Z\n",
#         #         "iget-object v0, p0, Lorg/telegram/ui/Stories/StealthModeAlert;->button:Lorg/telegram/ui/Components/Premium/PremiumButtonView;\n",
#         #         "sget v1, Lorg/telegram/messenger/R$string;->StealthModeIsActive:I\n",
#         #         "invoke-static {v1}, Lorg/telegram/messenger/LocaleController;->getString(I)Ljava/lang/String;\n",
#         #         "move-result-object v1\n",
#         #         "invoke-virtual {v0, v1, v2, p1}, Lorg/telegram/ui/Components/Premium/PremiumButtonView;->setOverlayText(Ljava/lang/String;ZZ)V\n",
#         #         "iget-object p1, p0, Lorg/telegram/ui/Stories/StealthModeAlert;->button:Lorg/telegram/ui/Components/Premium/PremiumButtonView;\n",
#         #         "iget-object p1, p1, Lorg/telegram/ui/Components/Premium/PremiumButtonView;->overlayTextView:Lorg/telegram/ui/Components/AnimatedTextView;\n",
#         #         "sget v0, Lorg/telegram/ui/ActionBar/Theme;->key_featuredStickers_buttonText:I\n",
#         #         "invoke-static {v0}, Lorg/telegram/ui/ActionBar/Theme;->getColor(I)I\n",
#         #         "move-result v0\n",
#         #         "invoke-virtual {p1, v0}, Lorg/telegram/ui/Components/AnimatedTextView;->setTextColor(I)V\n",
#         #         "return-void\n",
#         #         ".end method\n",
#         #     ]
#         # modify_method(file_path, "private updateButton(Z)V", new_method_code)
#         print(
#             f"{GREEN}INFO: {NC}MarkAsRead patch applied successfully."
#         )
#     else:
#         print(
#             f"{YELLOW}WARN: {NC}MarkAsRead patch not found in the file."
#         )


def modify_isChatNoForwards(file_path, declaration):
    """Saving Media From Forward Restricted Groups/Channels."""
    modify_method_return(file_path, declaration, "0x0", "isChatNoForwards")


def modify_checkCanOpenChat(file_path, declaration):
    """Access Banned Channels: always allow opening the chat."""
    modify_method_return(file_path, declaration, "0x1", "checkCanOpenChat")


def modify_get_sponsored_messages(file_path, declaration):
    """Return the existing no-sponsored-messages result."""
    new_method_code = [
        f".method {declaration}\n",
        "    .locals 1\n",
        "    # tgpatcher: getSponsoredMessages\n",
        "    const/4 v0, 0x0\n",
        "    return-object v0\n",
        ".end method\n",
    ]
    try:
        modify_method(file_path, declaration, new_method_code)
    except NoMethodFoundError as e:
        print(e)


def modify_is_sponsored_dis_method(file_path, declaration):
    """Force isSponsoredDisabled True"""
    new_method_code = [
        f".method {declaration}\n",
        "    .locals 2\n",
        "    # tgpatcher: isSponsoredDisabled\n",
        "    const/4 v0, 0x1\n",
        "    return v0\n",
        ".end method\n",
    ]
    try:
        modify_method(file_path, declaration, new_method_code)
    except NoMethodFoundError as e:
        print(e)


def modify_is_proxy_sponsored_method(file_path, declaration):
    """Remove Proxy Sponsored Channels"""
    new_method_code = [
        f".method {declaration}\n",
        "    .locals 0\n",
        "    # tgpatcher: checkPromoInfoInternal\n",
        "    return-void\n",
        ".end method\n",
    ]
    try:
        modify_method(file_path, declaration, new_method_code)
    except NoMethodFoundError as e:
        print(e)


def apply_stories_is_premium(root_directory):
    """Patch StoriesController.isPremium(J)Z, or its inlined comparator sites."""
    if apply_matched_patch(
        root_directory,
        "StoriesController",
        "isPremium(J)Z",
        modify_isPremium_stories,
        warn_on_failure=False,
    ):
        return
    owner_java = None
    analyzers = _load_sigmatcher_analyzers(root_directory)
    if analyzers is not None:
        try:
            matched = _resolve_analyzer(analyzers, "StoriesController", {})
            cls = matched.new
            owner_java = (
                f"L{cls.package.replace('.', '/')}/{cls.name};"
                if cls.package
                else f"L{cls.name};"
            )
        except (SigmatcherError, KeyError):
            owner_java = None
    modify_stories_premium_inline(root_directory, owner_java)


def modify_stories_premium_inline(root_directory, owner_java=None):
    """Patch isPremium(J) inlined into the stories comparator (no standalone method).

    R8 inlines the two isPremium(J) calls in a PeerStories comparator, leaving
    two ``getUser(...)`` -> ``User.premium`` reads in one method. Replace those
    reads with ``const/4 reg, 0x1`` only when exactly one such method exists.
    """
    candidates = []
    already = False
    if shutil.which("rg"):
        marker_scan = subprocess.run(
            [
                "rg",
                "-l",
                "--fixed-strings",
                "# tgpatcher: isPremiumStories",
                root_directory,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if marker_scan.stdout.strip():
            already = True
    for dirpath, _, filenames in os.walk(root_directory):
        for filename in filenames:
            if not filename.endswith(".smali"):
                continue
            file_path = os.path.join(dirpath, filename)
            try:
                content = Path(file_path).read_text(errors="ignore")
            except OSError:
                continue
            if "compare(Ljava/lang/Object;Ljava/lang/Object;)I" not in content:
                continue
            for method in re.finditer(
                r"(?ms)^\.method [^\n]+\n.*?^\.end method$", content
            ):
                body = method[0]
                if (
                    not body.splitlines()[0]
                    .removeprefix(".method ")
                    .strip()
                    .endswith("compare(Ljava/lang/Object;Ljava/lang/Object;)I")
                ):
                    continue
                if owner_java and owner_java not in body:
                    continue
                if "# tgpatcher: isPremiumStories" in body:
                    already = True
                hits = []
                for iget in re.finditer(
                    r"(?m)^[ \t]*iget-boolean (?P<reg>[vp]\d+), [vp]\d+, "
                    r"(?P<owner>L[^;\s]+;)->(?P<field>[A-Za-z0-9_$]+):Z$",
                    body,
                ):
                    prefix = body[max(0, iget.start() - 600) : iget.start()]
                    if re.search(
                        r"invoke-virtual \{[^}\n]+\}, [^;\n]+;->[^(]+\(Ljava/lang/Long;\)"
                        + re.escape(iget["owner"])
                        + r"$",
                        prefix,
                        re.MULTILINE,
                    ):
                        hits.append(iget)
                if len(hits) == 2:
                    if "# tgpatcher: isPremiumStories" in body:
                        already = True
                    else:
                        candidates.append((file_path, method, hits))
    if already:
        print(f"{GREEN}INFO: {NC}Stories isPremium comparator already patched.")
        return
    if len(candidates) != 1:
        print(
            f"{YELLOW}WARN: {NC}StoriesController.isPremium(J)Z is inlined and "
            f"{len(candidates)} comparator sites matched (expected 1); skipping."
        )
        return
    file_path, method, hits = candidates[0]
    body = method[0]
    patched = body
    for hit in reversed(hits):
        line_start = patched.rfind("\n", 0, hit.start()) + 1
        indent = hit[0][: len(hit[0]) - len(hit[0].lstrip())]
        patched = (
            patched[:line_start]
            + f"{indent}const/4 {hit['reg']}, 0x1\n"
            + patched[hit.end() + 1 :]
        )
    patched = patched.replace("\n", "\n    # tgpatcher: isPremiumStories\n", 1)
    content = Path(file_path).read_text()
    Path(file_path).write_text(
        content[: method.start()] + patched + content[method.end() :]
    )
    print(
        f"{GREEN}INFO: {NC}Patched inlined Stories isPremium(J) reads in {file_path}."
    )


def apply_certificate_patch(root_directory):
    """Patch the certificate fingerprint method, or its inlined caller block."""
    if apply_matched_patch(
        root_directory,
        "AndroidUtilities",
        "getCertificateSHA256Fingerprint()Ljava/lang/String;",
        modify_getCertificateSHA256Fingerprint,
        warn_on_failure=False,
    ):
        return
    modify_certificate_fingerprint_inline(root_directory)


def modify_certificate_fingerprint_inline(root_directory):
    """Patch the fingerprint computation inlined into ConnectionsManager.

    The standalone method may be inlined at its only call site. Replace the
    bytesToHex call in the X509 certificate block with the official fingerprint
    string, only when exactly one such block exists in the tree.
    """
    marker = "# tgpatcher: getCertificateSHA256Fingerprint"
    if shutil.which("rg"):
        result = subprocess.run(
            ["rg", "-l", "--fixed-strings", '"X509"', root_directory],
            capture_output=True,
            text=True,
            check=False,
        )
        files = [Path(line) for line in result.stdout.splitlines() if line]
    else:
        files = []
        for dirpath, _, filenames in os.walk(root_directory):
            for filename in filenames:
                if filename.endswith(".smali"):
                    path = Path(dirpath) / filename
                    try:
                        if '"X509"' in path.read_text(errors="ignore"):
                            files.append(path)
                    except OSError:
                        pass

    replacements = []
    for file_path in files:
        content = file_path.read_text(errors="ignore")
        for method in re.finditer(r"(?ms)^\.method [^\n]+\n.*?^\.end method$", content):
            body = method[0]
            if '"X509"' not in body or "CertificateFactory;->getInstance" not in body:
                continue
            if marker in body:
                print(
                    f"{GREEN}INFO: {NC}Certificate fingerprint already patched in {file_path}."
                )
                return
            for hit in re.finditer(
                r"(?m)^([ \t]*)invoke-static \{([vp]\d+)\}, [^;\n]+;->[^(]+\(\[B\)"
                r"Ljava/lang/String;[ \t]*\n"
                r"(?:[ \t]*(?:\.line \d+)?\n)*"
                r"[ \t]*move-result-object \2[ \t]*$",
                body,
            ):
                replacements.append((file_path, method, hit))

    if len(replacements) != 1:
        print(
            f"{YELLOW}WARN: {NC}AndroidUtilities.getCertificateSHA256Fingerprint not found "
            f"as a method and {len(replacements)} inlined X509 blocks matched "
            "(expected 1); skipping."
        )
        return

    file_path, method, hit = replacements[0]
    content = file_path.read_text()
    body = method[0]
    patched_body = (
        body[: hit.start()]
        + f"{hit[1]}# tgpatcher: getCertificateSHA256Fingerprint\n"
        + f'{hit[1]}const-string {hit[2]}, "49C1522548EBACD46CE322B6FD47F6092BB745D0F88082145CAF35E14DCC38E1"\n'
        + body[hit.end() :]
    )
    file_path.write_text(
        content[: method.start()] + patched_body + content[method.end() :]
    )
    print(f"{GREEN}INFO: {NC}Patched inlined certificate fingerprint in {file_path}.")


def modify_is_secret_media_static(file_path, declaration):
    """Modify static isSecretMedia(Message) to return false."""
    modify_method_return(file_path, declaration, "0x0", "isSecretMediaStatic")


def modify_is_secret_photo_or_video(file_path, declaration):
    """Modify static isSecretPhotoOrVideo(Message) to return false."""
    modify_method_return(file_path, declaration, "0x0", "isSecretPhotoOrVideo")


def modify_get_secret_time_left(file_path, declaration):
    """Make getSecretTimeLeft use Math.max(1, ...) instead of Math.max(0, ...)."""
    content = Path(file_path).read_text()
    method = re.search(
        rf"(?ms)^\.method {re.escape(declaration)}\n.*?^\.end method$", content
    )
    if not method:
        print(f"{YELLOW}WARN: {NC}Method {declaration} not found in {file_path}.")
        return
    body = method[0]
    if "# tgpatcher: getSecretTimeLeft" in body:
        print(f"{GREEN}INFO: {NC}Method {declaration} already patched.")
        return
    pattern = re.compile(
        r"(?m)^([ \t]*)const/4 (?P<reg>[vp]\d+), 0x0$(\n(?:[ \t]*(?:\.line \d+)?\n)*"
        r"[ \t]*invoke-static \{(?P=reg), [^}]+\}, [^;\n]+;->max\(II\)I$)"
    )
    hits = list(pattern.finditer(body))
    if len(hits) != 1:
        print(
            f"{YELLOW}WARN: {NC}Unexpected getSecretTimeLeft layout in {file_path} "
            f"({declaration}), found {len(hits)} Math.max(0, ...) sites."
        )
        return
    hit = hits[0]
    patched = (
        body[: hit.start()]
        + f"{hit[1]}# tgpatcher: getSecretTimeLeft\n"
        + f"{hit[1]}const/4 {hit['reg']}, 0x1{hit[3]}"
        + body[hit.end() :]
    )
    Path(file_path).write_text(
        content[: method.start()] + patched + content[method.end() :]
    )
    print(f"{GREEN}INFO: {NC}Method {declaration} modified successfully.")


def apply_secret_media(root_directory):
    """Apply the Secret Media Enabler patches to MessageObject methods."""
    matched = False
    for descriptor, definition_name, modifier in [
        ("isSecretMedia()Z", "isSecretMedia", modify_is_secret_media),
        (
            "isSecretMedia(Lorg/telegram/tgnet/TLRPC$Message;)Z",
            "isSecretMediaStatic",
            modify_is_secret_media_static,
        ),
        (
            "isSecretPhotoOrVideo(Lorg/telegram/tgnet/TLRPC$Message;)Z",
            "isSecretPhotoOrVideoStatic",
            modify_is_secret_photo_or_video,
        ),
    ]:
        matched = (
            apply_matched_patch(
                root_directory,
                "MessageObject",
                descriptor,
                modifier,
                definition_name=definition_name,
                warn_on_failure=False,
            )
            or matched
        )
    time_left = apply_matched_patch(
        root_directory,
        "MessageObject",
        "getSecretTimeLeft()I",
        modify_get_secret_time_left,
        warn_on_failure=False,
    )
    if not matched:
        print(f"{YELLOW}WARN: {NC}No Secret Media methods matched in {root_directory}.")
    elif not time_left:
        print(
            f"{GREEN}INFO: {NC}getSecretTimeLeft inlined/removed in this build; "
            "skipping (isSecretMedia now returns false anyway)."
        )


def apply_is_chat_no_forwards(root_directory):
    """Patch both isChatNoForwards overloads in MessagesController."""
    chat = apply_matched_patch(
        root_directory,
        "MessagesController",
        "isChatNoForwards(Lorg/telegram/tgnet/TLRPC$Chat;)Z",
        modify_isChatNoForwards,
        definition_name="isChatNoForwardsChat",
        warn_on_failure=False,
    )
    long = apply_matched_patch(
        root_directory,
        "MessagesController",
        "isChatNoForwards(J)Z",
        modify_isChatNoForwards,
        definition_name="isChatNoForwardsLong",
        warn_on_failure=False,
    )
    if chat and long:
        return
    if chat:
        print(
            f"{GREEN}INFO: {NC}isChatNoForwards(J)Z inlined in this build; "
            "patching the Chat overload covers it."
        )
    elif long:
        print(
            f"{GREEN}INFO: {NC}isChatNoForwards(Chat)Z not matched; "
            "patched the (J)Z overload only."
        )
    else:
        print(
            f"{YELLOW}WARN: {NC}MessagesController.isChatNoForwards not matched "
            f"in {root_directory}."
        )


def apply_check_can_open_chat(root_directory):
    """Patch the checkCanOpenChat overloads in MessagesController."""
    progress = apply_matched_patch(
        root_directory,
        "MessagesController",
        "checkCanOpenChat(Landroid/os/Bundle;Lorg/telegram/ui/ActionBar/BaseFragment;"
        "Lorg/telegram/messenger/MessageObject;"
        "Lorg/telegram/messenger/browser/Browser$Progress;)Z",
        modify_checkCanOpenChat,
        definition_name="checkCanOpenChatProgress",
        warn_on_failure=False,
    )
    message = apply_matched_patch(
        root_directory,
        "MessagesController",
        "checkCanOpenChat(Landroid/os/Bundle;Lorg/telegram/ui/ActionBar/BaseFragment;"
        "Lorg/telegram/messenger/MessageObject;)Z",
        modify_checkCanOpenChat,
        definition_name="checkCanOpenChatMessage",
        warn_on_failure=False,
    )
    base = apply_matched_patch(
        root_directory,
        "MessagesController",
        "checkCanOpenChat(Landroid/os/Bundle;Lorg/telegram/ui/ActionBar/BaseFragment;)Z",
        modify_checkCanOpenChat,
        definition_name="checkCanOpenChat",
        warn_on_failure=False,
    )
    if progress:
        if not (message and base):
            print(
                f"{GREEN}INFO: {NC}checkCanOpenChat delegating overloads inlined "
                "in this build; patched the main overload."
            )
    elif message or base:
        print(
            f"{YELLOW}WARN: {NC}checkCanOpenChat main overload not matched; "
            "patched delegating overload(s) only."
        )
    else:
        print(
            f"{YELLOW}WARN: {NC}MessagesController.checkCanOpenChat not matched "
            f"in {root_directory}."
        )


def _write_hook_smali(messages_storage_path):
    hook_path = _hook_smali_path(messages_storage_path)
    hook_path.parent.mkdir(parents=True, exist_ok=True)
    hook_path.write_text(HOOK_SMALI)
    print(f"{GREEN}INFO: {NC}Wrote {hook_path}")


def modify_mark_deleted_guard(file_path, declaration):
    """Insert the Hook.candelMessages guard at the start of markMessagesAsDeleted."""
    _write_hook_smali(file_path)
    content = Path(file_path).read_text()
    method = re.search(
        rf"(?ms)^\.method {re.escape(declaration)}\n.*?^\.end method$", content
    )
    if not method:
        print(f"{YELLOW}WARN: {NC}Method {declaration} not found in {file_path}.")
        return
    body = method[0]
    if "# tgpatcher: markMessagesAsDeleted" in body:
        print(f"{GREEN}INFO: {NC}Method {declaration} already patched.")
        return

    locals_match = re.search(r"(?m)^([ \t]*)\.locals[ \t]+(\d+)[ \t]*$", body)
    if not locals_match:
        print(
            f"{YELLOW}WARN: {NC}Unexpected markMessagesAsDeleted frame in {file_path} "
            f"({declaration}); skipping."
        )
        return
    patched = body
    if int(locals_match[2]) < 1:
        patched = (
            patched[: locals_match.start()]
            + f"{locals_match[1]}.locals 1"
            + patched[locals_match.end() :]
        )
        locals_match = re.search(r"(?m)^([ \t]*)\.locals[ \t]+(\d+)[ \t]*$", patched)
    # Insert after any method annotation block following .locals.
    insert_at = locals_match.end()
    annotation_tail = re.match(
        r"(?ms)(?:[ \t]*\n)*[ \t]*\.annotation\b.*?^[ \t]*\.end annotation[ \t]*$",
        patched[insert_at:],
    )
    if annotation_tail:
        insert_at += annotation_tail.end()
    guard = (
        "\n    # tgpatcher: markMessagesAsDeleted\n"
        "    sget-boolean v0, Lorg/telegram/abhi/Hook;->candelMessages:Z\n"
        "    if-eqz v0, :cond_tgpatcher_del\n"
        "    const/4 v0, 0x0\n"
        "    return-object v0\n"
        "    :cond_tgpatcher_del\n"
    )
    patched = patched[:insert_at] + guard + patched[insert_at:]
    Path(file_path).write_text(
        content[: method.start()] + patched + content[method.end() :]
    )
    print(f"{GREEN}INFO: {NC}Method {declaration} modified successfully.")


def _anti_toggle_hook_code(preserve_reg="v3", checked_reg="v4"):
    """Code appended to the copied TextCell setter: toast + Hook sync from the checked param.

    ``preserve_reg`` holds the copied method's ``this`` (saved at method entry,
    since the original body may overwrite p0 before returning).
    """
    return [
        "    sget-boolean v0, Lorg/telegram/abhi/Hook;->candelMessages:Z\n",
        f"    if-eq v0, {checked_reg}, :cond_tgpatcher_skip\n",
        f"    invoke-virtual {{{preserve_reg}}}, Landroid/view/View;->getContext()Landroid/content/Context;\n",
        "    move-result-object v1\n",
        '    const-string v0, "Turned off"\n',
        f"    if-eqz {checked_reg}, :cond_tgpatcher\n",
        '    const-string v0, "Turned on"\n',
        "    :cond_tgpatcher\n",
        "    const/4 v2, 0x1\n",
        "    invoke-static {v1, v0, v2}, Landroid/widget/Toast;->makeText(Landroid/content/Context;Ljava/lang/CharSequence;I)Landroid/widget/Toast;\n",
        "    move-result-object v0\n",
        "    invoke-virtual {v0}, Landroid/widget/Toast;->show()V\n",
        f"    if-eqz {checked_reg}, :cond_tgpatcher2\n",
        "    # tgpatcher: setTextAndCheck2\n",
        "    invoke-static {v1}, Lorg/telegram/abhi/Hook;->hook(Landroid/content/Context;)V\n",
        "    goto :goto_tgpatcher\n",
        "    :cond_tgpatcher2\n",
        "    invoke-static {v1}, Lorg/telegram/abhi/Hook;->unhook(Landroid/content/Context;)V\n",
        "    :goto_tgpatcher\n",
        "    :cond_tgpatcher_skip\n",
        "    return-void\n",
    ]


def _find_anti_toggle_bind(root_directory):
    """Locate ShowAds row binds: getUserFull(J)UserFull -> iget-boolean on it -> TextCell setter.

    Returns a list of candidate dicts (file, method match, invoke match, owner, setter name, regs).
    """
    candidates = []
    if shutil.which("rg"):
        scan = subprocess.run(
            [
                "rg",
                "-l",
                "--fixed-strings",
                "(Ljava/lang/CharSequence;ZZ)V",
                root_directory,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        files = [Path(line) for line in scan.stdout.splitlines() if line]
    else:
        files = []
        for path in Path(root_directory).rglob("*.smali"):
            try:
                if "(Ljava/lang/CharSequence;ZZ)V" in path.read_text(errors="ignore"):
                    files.append(path)
            except OSError:
                pass

    for file_path in files:
        try:
            content = file_path.read_text(errors="ignore")
        except OSError:
            continue
        for method in re.finditer(
            r"(?ms)^\.method ([^\n]+)\n.*?^\.end method$", content
        ):
            body = method[0]
            for inv in re.finditer(
                r"invoke-virtual \{([^}]+)\}, (?P<owner>L[^;\s]+;)->"
                r"(?P<name>[A-Za-z0-9_$<>]+)\(Ljava/lang/CharSequence;ZZ\)V",
                body,
            ):
                window = body[max(0, inv.start() - 1200) : inv.start()]
                matched_userfull = False
                for get_user in re.finditer(
                    r"invoke-virtual \{[^}]+\}, [^;\n]+;->[^(]+\(J\)(?P<ut>L[^;]+;)\n",
                    window,
                ):
                    if re.search(
                        r"iget-boolean [vp]\d+, [vp]\d+, "
                        + re.escape(get_user["ut"])
                        + r"->",
                        window[get_user.end() :],
                    ):
                        matched_userfull = True
                        break
                if matched_userfull:
                    candidates.append(
                        {
                            "file": file_path,
                            "method": method,
                            "invoke": inv,
                            "owner": inv["owner"],
                            "name": inv["name"],
                            "regs": [r.strip() for r in inv.group(1).split(",")],
                        }
                    )
    return candidates


def _copy_textcell_setter(root_directory, owner_java, setter_name):
    """Copy the renamed TextCell setter to <name>2 with Hook toggle code appended."""
    rel_path = owner_java[1:-1] + ".smali"
    file_path = None
    for dirpath, _, filenames in os.walk(root_directory):
        for filename in filenames:
            candidate = Path(dirpath) / filename
            if str(candidate).replace(os.sep, "/").endswith("/" + rel_path):
                file_path = str(candidate)
                break
        if file_path:
            break
    if not file_path:
        simple_name = owner_java[1:-1].split("/")[-1]
        file_path = find_smali_file(root_directory, f"{simple_name}.smali")
    if not file_path:
        print(
            f"{YELLOW}WARN: {NC}TextCell class file {simple_name}.smali not found for {owner_java}."
        )
        return None

    if setter_name.endswith("2") and find_method_declaration(
        file_path, f"{setter_name[:-1]}(Ljava/lang/CharSequence;ZZ)V"
    ):
        setter_name = setter_name[:-1]
    new_name = setter_name + "2"
    new_descriptor = f"{new_name}(Ljava/lang/CharSequence;ZZ)V"
    existing_decl = find_method_declaration(file_path, new_descriptor)
    if existing_decl:
        existing_content = Path(file_path).read_text()
        existing = re.search(
            rf"(?ms)^\.method {re.escape(existing_decl)}\n.*?^\.end method$",
            existing_content,
        )
        if existing and "cond_tgpatcher_skip" in existing[0]:
            print(
                f"{GREEN}INFO: {NC}Method {new_descriptor} already exists in {file_path}."
            )
            return new_name
        if existing:
            print(f"{GREEN}INFO: {NC}Replacing outdated setter copy in {file_path}.")
            Path(file_path).write_text(
                existing_content[: existing.start()]
                + existing_content[existing.end() :]
            )
        else:
            return new_name

    declaration = find_method_declaration(
        file_path, f"{setter_name}(Ljava/lang/CharSequence;ZZ)V"
    )
    if not declaration:
        print(
            f"{YELLOW}WARN: {NC}Setter {setter_name}(Ljava/lang/CharSequence;ZZ)V not found in {file_path}."
        )
        return None

    content = Path(file_path).read_text()
    method = re.search(
        rf"(?ms)^\.method {re.escape(declaration)}\n.*?^\.end method$", content
    )
    if not method:
        print(f"{YELLOW}WARN: {NC}Setter body not found in {file_path}.")
        return None
    body = method[0]

    locals_match = re.search(r"(?m)^[ \t]*\.locals[ \t]+(\d+)[ \t]*$", body)
    if not locals_match:
        print(
            f"{YELLOW}WARN: {NC}Unsupported frame (.registers?) for setter in {file_path}; skipping copy."
        )
        return None

    copy_body = body.replace(f" {setter_name}(", f" {new_name}(", 1)
    locals_count = int(locals_match[1])
    preserved_reg = f"v{max(locals_count, 3)}"
    checked_reg = f"v{max(locals_count, 3) + 1}"
    copy_body = re.sub(
        r"(?m)^([ \t]*\.locals[ \t]+)\d+",
        rf"\g<1>{max(locals_count, 3) + 2}",
        copy_body,
        count=1,
    )
    locals_line = re.search(r"(?m)^[ \t]*\.locals[ \t]+\d+[ \t]*$", copy_body)
    copy_body = (
        copy_body[: locals_line.end()]
        + f"\n    move-object {preserved_reg}, p0\n    move {checked_reg}, p2"
        + copy_body[locals_line.end() :]
    )

    return_index = copy_body.rfind("return-void")
    if return_index == -1:
        print(f"{YELLOW}WARN: {NC}No return-void in setter copy source {file_path}.")
        return None
    line_start = copy_body.rfind("\n", 0, return_index)
    line_end = copy_body.find("\n", return_index)
    copy_body = (
        copy_body[: line_start + 1]
        + "".join(_anti_toggle_hook_code(preserved_reg, checked_reg))
        + copy_body[line_end + 1 :]
    )

    with open(file_path, "a") as file:
        if not content.endswith("\n"):
            file.write("\n")
        file.write("\n" + copy_body + "\n")
    print(
        f"{GREEN}INFO: {NC}Copied {owner_java}->{setter_name} to {new_name} in {file_path}."
    )
    return new_name


def _apply_anti_toggle_bind(candidate, new_name):
    """Repoint the ShowAds bind site to the copied setter with the custom label."""
    file_path = candidate["file"]
    method = candidate["method"]
    inv = candidate["invoke"]
    body = method[0]
    if "# tgpatcher: anti-delete toggle" in body:
        print(
            f"{GREEN}INFO: {NC}Anti-delete toggle bind already patched in {file_path}."
        )
        return True

    regs = candidate["regs"]
    if len(regs) != 4:
        print(f"{YELLOW}WARN: {NC}Unexpected setter invoke registers in {file_path}.")
        return False
    text_reg = regs[1]

    patched_body = (
        body[: inv.start()]
        + body[inv.start() : inv.end()].replace(
            f"->{candidate['name']}(", f"->{new_name}(", 1
        )
        + body[inv.end() :]
    )

    get_string = re.compile(
        r"(?m)^([ \t]*)invoke-(?:static|virtual)(?:/range)? \{[^}]*\b"
        + re.escape(text_reg)
        + r"\b[^}]*\}, [^;\n]+;->[^(]+\([^)]*\)Ljava/lang/String;[ \t]*\n"
        r"(?:[ \t]*(?:\.line \d+)?\n)*"
        r"[ \t]*move-result-object " + re.escape(text_reg) + r"[ \t]*$"
    )
    hits = list(get_string.finditer(patched_body[: inv.start()]))
    if len(hits) != 1:
        print(
            f"{YELLOW}WARN: {NC}Expected one getString call for the toggle text in {file_path}, "
            f"found {len(hits)}; skipping bind patch."
        )
        return False
    hit = hits[0]
    patched_body = (
        patched_body[: hit.start()]
        + f'{hit[1]}# tgpatcher: anti-delete toggle\n{hit[1]}const-string {text_reg}, "Do Not Delete Messages"\n'
        + patched_body[hit.end() :]
    )

    content = Path(file_path).read_text()
    Path(file_path).write_text(
        content[: method.start()] + patched_body + content[method.end() :]
    )
    print(f"{GREEN}INFO: {NC}Patched Anti-delete toggle bind in {file_path}.")
    return True


def _apply_anti_toggle_obfuscated(root_directory):
    """Apply the Anti-delete toggle UI on obfuscated builds. Returns True on success."""
    candidates = _find_anti_toggle_bind(root_directory)
    if len(candidates) != 1:
        print(
            f"{YELLOW}WARN: {NC}Anti-delete toggle UI unavailable in this build "
            f"({len(candidates)} ShowAds bind candidates matched, expected 1); "
            "guard installed but defaults to off."
        )
        return False
    candidate = candidates[0]
    new_name = _copy_textcell_setter(
        root_directory, candidate["owner"], candidate["name"]
    )
    if not new_name:
        print(
            f"{YELLOW}WARN: {NC}Anti-delete toggle UI unavailable (setter copy failed); "
            "guard installed but defaults to off."
        )
        return False
    return _apply_anti_toggle_bind(candidate, new_name)


def apply_anti_delete(root_directory):
    """Apply the Anti Messages Delete patch."""
    matched = apply_matched_patch(
        root_directory,
        "MessagesStorage",
        "markMessagesAsDeleted(JLjava/util/ArrayList;ZZII)Ljava/util/ArrayList;",
        modify_mark_deleted_guard,
        warn_on_failure=False,
    )
    legacy = apply_matched_patch(
        root_directory,
        "MessagesStorage",
        "markMessagesAsDeleted(JIZZ)Ljava/util/ArrayList;",
        modify_mark_deleted_guard,
        definition_name="markMessagesAsDeletedLegacy",
        warn_on_failure=False,
    )
    if not (matched or legacy):
        print(
            f"{YELLOW}WARN: {NC}MessagesStorage.markMessagesAsDeleted not matched "
            f"in {root_directory}."
        )
        return False

    apply_matched_patch(
        root_directory,
        "LaunchActivity",
        "onCreate(Landroid/os/Bundle;)V",
        modify_del_oncreate_method,
    )

    # Toggle UI row (ShowAds): exact-name path on unobfuscated builds, or the
    # renamed TextCell setter + bind site located generically on obfuscated builds.
    text_cell_path = find_smali_file(root_directory, "TextCell.smali")
    if not text_cell_path:
        return _apply_anti_toggle_obfuscated(root_directory)

    search_pattern = r"sget\s([v|p]\d),\sLorg/telegram/messenger/R\$string;->ShowAds:I\n+\s+(invoke-static\s{\1},\sLorg/telegram/messenger/LocaleController;->getString\(I\)Ljava/lang/String;\n+\s+move-result-object\s\1|goto\s:goto_\d+)((\n.*)*?)invoke-virtual\s({.*}),\sLorg/telegram/ui/Cells/TextCell;->setTextAndCheck\(Ljava/lang/CharSequence;ZZ\)V"
    search_pattern2 = r"sget\s([v|p]\d),\sLorg/telegram/messenger/R\$string;->ShowAdsInfo:I\n+\s+(invoke-static\s{\1},\sLorg/telegram/messenger/LocaleController;->getString\(I\)Ljava/lang/String;\n+\s+move-result-object\s\1|goto\s:goto_\d+)"
    search_pattern3 = r"sget\s([v|p]\d),\sLorg/telegram/messenger/R\$string;->ShowAdsTitle:I\n+\s+(invoke-static\s{\1},\sLorg/telegram/messenger/LocaleController;->getString\(I\)Ljava/lang/String;\n+\s+move-result-object\s\1|goto\s:goto_\d+)"
    replace_pattern = r'const-string \1, "Do Not Delete Messages"\n\3\4\n    invoke-virtual \5, Lorg/telegram/ui/Cells/TextCell;->setTextAndCheck2(Ljava/lang/CharSequence;ZZ)V'
    replace_pattern2 = r'const-string \1, "After enabling or disabling the feature, ensure you revisit this page for the changes to take effect.\\nMod by Abhi"'
    replace_pattern3 = r'const-string \1, "Anti-Delete Messages"\n    invoke-virtual {v1, \1}, Lorg/telegram/ui/Cells/HeaderCell;->setText(Ljava/lang/CharSequence;)V\n    return-void'

    for search, replace in [
        (search_pattern, replace_pattern),
        (search_pattern2, replace_pattern2),
        (search_pattern3, replace_pattern3),
    ]:
        apply_regex(root_directory, search, replace)

    return create_delcopy_method(text_cell_path)


def automate_modification(root_directory, target_file, modification_function):
    """Automate the process of finding the 'relevant smali file' and applying the modification."""
    smali_file_path = find_smali_file(root_directory, target_file)

    if smali_file_path:
        print(f"{GREEN}INFO: {NC}Found {target_file} at: {smali_file_path}")
        modification_function(smali_file_path)
    else:
        print(f"{YELLOW}WARN: {NC}{target_file} not found in {root_directory}.")


def automate_method_modification(root_directory, method_name, modification_function):
    """Automate the process of finding the 'method in smali files' and applying the modification."""
    smali_file_path = find_smali_file_by_method(root_directory, method_name)

    if smali_file_path:
        print(f"{GREEN}INFO: {NC}Found the method in file: {smali_file_path}")
        modification_function(smali_file_path, method_name)
    else:
        print(
            f"{YELLOW}WARN: {NC}Method {method_name} not found in any file under {root_directory}."
        )


def apply_patches(patches, exclude=None):
    """Apply all patches except the ones specified in the exclude list."""
    for key, value in patches.items():
        if key not in exclude:
            value[1]()


def main(selected_patch=None, root_directory=None):
    """Main function to handle user input and apply patches."""

    if root_directory == "Telegram":
        root_directory = (
            input("Give me the decompiled directory path (Default is 'Telegram'): ")
            or root_directory
        )

    patches = {
        "0": (
            f"{BLUE}Apply all patches [Except Anti Messages Delete Patch]{NC}",
            lambda: apply_patches(patches, exclude=["0", "00", "16"]),
        ),
        "00": (
            f"{BLUE}Apply all patches [Including Anti Messages Delete Patch]{NC}",
            lambda: apply_patches(patches, exclude=["0", "00"]),
        ),
        "1": (
            f"Disable Signature Verification {YELLOW}(Must for Telegram){NC}",
            lambda: apply_certificate_patch(root_directory),
        ),
        "2": (
            "Modify isPremium method to true",
            lambda: apply_matched_patch(
                root_directory, "UserConfig", "isPremium()Z", modify_isPremium
            ),
        ),
        "3": (
            "Modify isPremium method for Stories to true",
            lambda: apply_stories_is_premium(root_directory),
        ),
        "4": (
            "Suppress outgoing story read receipts",
            lambda: apply_matched_patch(
                root_directory,
                "StoriesController",
                "markStoryAsRead(Lorg/telegram/tgnet/tl/TL_stories$PeerStories;"
                "Lorg/telegram/tgnet/tl/TL_stories$StoryItem;Z)Z",
                modify_markStories_method,
            ),
        ),
        "5": (
            "Modify isPremiumFeatureAvailable method to true",
            lambda: apply_matched_patch(
                root_directory,
                "ProfileActivity$SearchAdapter",
                "isPremiumFeatureAvailable(II)Z",
                modify_isPremiumFeatureAvailable_method,
            ),
        ),
        "6": (
            "Modify updateParams method for speed boost",
            lambda: apply_matched_patch(
                root_directory,
                "FileLoadOperation",
                "updateParams()V",
                modify_updateParams_method,
            ),
        ),
        "7": (
            "Modify isChatNoForwards methods in MessagesController.smali",
            lambda: apply_is_chat_no_forwards(root_directory),
        ),
        "8": (
            "Access Banned Channels Patch: Modify checkCanOpenChat methods",
            lambda: apply_check_can_open_chat(root_directory),
        ),
        "9": (
            "Access Banned Channels: Apply isRestrictedMessage patch",
            lambda: apply_isRestrictedMessage(root_directory),
        ),
        "10": (
            "Apply enableSavingMedia patch",
            lambda: apply_enableSavingMedia(root_directory),
        ),
        "11": (
            "Apply premiumLocked patch",
            lambda: apply_premiumLocked(root_directory),
        ),
        "12": (
            "Enable Screenshots",
            lambda: (
                apply_EnableScreenshots(root_directory),
                apply_EnableScreenshots2(root_directory),
                apply_EnableScreenshots3(root_directory),
            ),
        ),
        "13": (
            "Suppress sponsored messages in chats and channels",
            lambda: apply_matched_patch(
                root_directory,
                "MessagesController",
                "getSponsoredMessages(J)Lorg/telegram/messenger/MessagesController$SponsoredMessagesInfo;",
                modify_get_sponsored_messages,
            ),
        ),
        "14": (
            "Remove Proxy Sponsored Channels",
            lambda: apply_matched_patch(
                root_directory,
                "MessagesController",
                "checkPromoInfoInternal(Z)V",
                modify_is_proxy_sponsored_method,
            ),
        ),
        "15": (
            "Modify Secret Media methods (for Secret Media Enabler)",
            lambda: apply_secret_media(root_directory),
        ),
        "16": (
            "Apply Anti Messages Delete Patch",
            lambda: apply_anti_delete(root_directory),
        ),
        "17": (
            "Modify isSponsoredDisabled to always return true",
            lambda: apply_matched_patch(
                root_directory,
                "MessagesController",
                "isSponsoredDisabled()Z",
                modify_is_sponsored_dis_method,
            ),
        ),
    }

    if not selected_patch:
        print("Select patches to apply (comma-separated):")
        for key, (description, _) in patches.items():
            print(f"{key}: {description}")

        selected_patches = input("Enter patch numbers: ").split(",")
        selected_patches = [patch.strip() for patch in selected_patches]
    else:
        selected_patches = [selected_patch]

    for patch in selected_patches:
        if patch in patches:
            print(
                f"{YELLOW}START: {NC}Applying patch {patch}: {BLUE}{patches[patch][0]}{NC}"
            )
            patches[patch][1]()
        else:
            print(f"{RED}ERROR: {NC}Invalid patch number: {patch}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        prog="tgpatcher", description="Telegram Patches (Mod) Applier"
    )

    parser.add_argument(
        "--normal",
        help="Normal Mod Patches",
        required=False,
        action=argparse.BooleanOptionalAction,
    )
    parser.add_argument(
        "--anti",
        help="Normal + Anti Mod Patches",
        required=False,
        action=argparse.BooleanOptionalAction,
    )
    parser.add_argument(
        "--dir", help="Specify the directory", required=False, default="Telegram"
    )

    args = parser.parse_args()

    try:
        if args.normal:
            main(selected_patch="0", root_directory=args.dir)
        elif args.anti:
            main(selected_patch="00", root_directory=args.dir)
        else:
            main(root_directory=args.dir)
    except KeyboardInterrupt:
        print(f"\n{RED}ERROR: {NC}Script interrupted by user.")
        sys.exit(1)
