def execute_task(task):
    """
    Execute a simple task and return its status.
    """

    if not task:
        return {
            "status": "failed",
            "message": "Task is empty"
        }

    try:
        result = f"Task received: {task}"

        return {
            "status": "success",
            "message": result
        }

    except Exception as error:
        return {
            "status": "failed",
            "message": str(error)
        }


def execute_task_list(tasks):
    results = []

    for task in tasks:
        results.append(execute_task(task))

    return results