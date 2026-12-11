from pydantic import DirectoryPath, field_validator
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    database_host: str
    database_name: str
    user_name: str
    password: str
    # Existing folder shared with the image classifier; images are stored in its data/ subfolder
    shared_path: DirectoryPath

    @field_validator("shared_path", mode="before")
    @classmethod
    def shared_path_is_set(cls, value):
        if value == "":  # would otherwise mean the current directory
            raise ValueError("must be set to an existing folder")
        return value

    class Config:
        env_file = ".env"
        # Validation errors would otherwise print the database password
        hide_input_in_errors = True
